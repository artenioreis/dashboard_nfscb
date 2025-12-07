from flask import Flask, render_template, jsonify, request
from flask_cors import CORS
import pyodbc
import pandas as pd
from datetime import datetime, timedelta
import os
import traceback
import folium
from geopy.geocoders import Nominatim
from geopy.extra.rate_limiter import RateLimiter
import time

# Inicialização do aplicativo Flask e configuração do CORS
app = Flask(__name__)
CORS(app)

# --- CONFIGURAÇÃO DE GEOLOCALIZAÇÃO ---
# Inicializa o geolocator e um cache para evitar buscas repetidas
geolocator = Nominatim(user_agent="nfscb_dashboard_app")
geocode = RateLimiter(geolocator.geocode, min_delay_seconds=1, return_value_on_exception=None)
location_cache = {}

# --- CONFIGURAÇÃO DO BANCO DE DADOS ---
def get_connection():
    """Estabelece e retorna uma conexão com o banco de dados SQL Server."""
    try:
        conn_str = (
            'DRIVER={ODBC Driver 18 for SQL Server};'
            'SERVER=localhost;'
            'DATABASE=DMD;'
            'UID=sa;'
            'PWD=arte171721;'
            'Encrypt=yes;'
            'TrustServerCertificate=yes;'
        )
        conn = pyodbc.connect(conn_str)
        return conn
    except Exception as e:
        print(f"Erro na conexão com o banco: {e}")
        return None

# --- FUNÇÕES AUXILIARES ---
def converter_tipos_dados(df):
    """Converte colunas numéricas de um DataFrame, tratando erros."""
    df_convertido = df.copy()
    colunas_numericas = ['Vlr_TotalNota', 'Vlr_IcmsNor', 'Vlr_Ipi', 'Qtd_Itens', 'Qtd_Peso']
    for coluna in colunas_numericas:
        if coluna in df_convertido.columns:
            df_convertido[coluna] = pd.to_numeric(df_convertido[coluna], errors='coerce').fillna(0)
    return df_convertido

# --- ROTAS PARA RENDERIZAR PÁGINAS HTML ---
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/dashboard')
def dashboard():
    return render_template('dashboard.html')

@app.route('/analise')
def analise():
    return render_template('analise.html')

@app.route('/mapa')
def mapa():
    return render_template('mapa_vendas.html')

# --- ENDPOINTS DA API (PARA FORNECER DADOS) ---

@app.route('/api/filtros')
def get_filtros():
    """Fornece as opções de filtros (datas, estados, etc.) para os painéis."""
    try:
        conn = get_connection()
        if not conn:
            return jsonify({'error': 'Não foi possível conectar ao banco de dados'}), 500
        
        with conn:
            query_datas = "SELECT MIN(Dat_Emissao) as data_inicio, MAX(Dat_Emissao) as data_fim FROM nfscb"
            df_datas = pd.read_sql(query_datas, conn)

            query_estados = "SELECT DISTINCT Estado FROM nfscb WHERE Estado IS NOT NULL AND Estado != '' ORDER BY Estado"
            df_estados = pd.read_sql(query_estados, conn)

            query_cidades = "SELECT DISTINCT Cidade FROM nfscb WHERE Cidade IS NOT NULL AND Cidade != '' ORDER BY Cidade"
            df_cidades = pd.read_sql(query_cidades, conn)

            query_vendedores = "SELECT DISTINCT Cod_Vendedor FROM nfscb WHERE Cod_Vendedor IS NOT NULL AND Cod_Vendedor != '' ORDER BY Cod_Vendedor"
            df_vendedores = pd.read_sql(query_vendedores, conn)

        data_inicio = pd.to_datetime(df_datas['data_inicio'].iloc[0]) if not df_datas.empty and not pd.isna(df_datas['data_inicio'].iloc[0]) else datetime.now() - timedelta(days=365)
        data_fim = pd.to_datetime(df_datas['data_fim'].iloc[0]) if not df_datas.empty and not pd.isna(df_datas['data_fim'].iloc[0]) else datetime.now()
        
        return jsonify({
            'datas': {'inicio': data_inicio.strftime('%Y-%m-%d'), 'fim': data_fim.strftime('%Y-%m-%d')},
            'estados': df_estados['Estado'].tolist(),
            'cidades': df_cidades['Cidade'].tolist(),
            'vendedores': df_vendedores['Cod_Vendedor'].tolist()
        })
    except Exception as e:
        print(f"Erro em /api/filtros: {e}")
        return jsonify({'error': str(e)}), 500

@app.route('/api/dados_principais', methods=['POST'])
def dados_principais():
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Nenhum dado recebido'}), 400
            
        filtros = data
        
        conn = get_connection()
        if not conn:
            return jsonify({'error': 'Não foi possível conectar ao banco de dados'}), 500
        
        query_base = "SELECT Dat_Emissao, Vlr_TotalNota, Cidade, Estado, Cod_Vendedor FROM nfscb WHERE Status = 'F' AND Tip_Saida = 'V'"
        params = []
        
        if filtros.get('data_inicio'):
            query_base += " AND Dat_Emissao >= CONVERT(datetime, ?, 120)"
            params.append(filtros['data_inicio'])
        if filtros.get('data_fim'):
            query_base += " AND Dat_Emissao <= CONVERT(datetime, ?, 120)"
            params.append(filtros['data_fim'])
        if filtros.get('estado') and filtros['estado'] != 'todos':
            query_base += " AND Estado = ?"
            params.append(filtros['estado'])
        if filtros.get('cidade') and filtros['cidade'] != 'todos':
            query_base += " AND Cidade = ?"
            params.append(filtros['cidade'])
        if filtros.get('vendedor') and filtros['vendedor'] != 'todos':
            query_base += " AND Cod_Vendedor = ?"
            params.append(filtros['vendedor'])
        
        with conn:
            df = pd.read_sql(query_base, conn, params=params)
        
        if df.empty:
            return jsonify({ 'total_vendas': 0, 'total_notas': 0, 'ticket_medio': 0, 'top_cidades': [], 'vendas_estado': [], 'vendas_mes': [], 'top_vendedores': [], 'filtros_aplicados': filtros })
        
        df = converter_tipos_dados(df)
        
        total_vendas = df['Vlr_TotalNota'].sum()
        total_notas = len(df)
        ticket_medio = total_vendas / total_notas if total_notas > 0 else 0
        
        top_cidades = df.groupby('Cidade')['Vlr_TotalNota'].sum().nlargest(10).reset_index().rename(columns={'Vlr_TotalNota': 'Total_Vendas'})
        vendas_estado = df.groupby('Estado')['Vlr_TotalNota'].sum().reset_index().rename(columns={'Vlr_TotalNota': 'Total_Vendas'})
        
        df['Dat_Emissao'] = pd.to_datetime(df['Dat_Emissao'])
        df['Mes_Ano'] = df['Dat_Emissao'].dt.to_period('M').astype(str)
        vendas_mes = df.groupby('Mes_Ano')['Vlr_TotalNota'].sum().reset_index().rename(columns={'Vlr_TotalNota': 'Total_Vendas'})
        
        top_vendedores = df.groupby('Cod_Vendedor')['Vlr_TotalNota'].sum().nlargest(10).reset_index().rename(columns={'Cod_Vendedor': 'Vendedor', 'Vlr_TotalNota': 'Total_Vendas'})
        
        return jsonify({
            'total_vendas': float(total_vendas), 'total_notas': int(total_notas), 'ticket_medio': float(ticket_medio),
            'top_cidades': top_cidades.to_dict('records'), 'vendas_estado': vendas_estado.to_dict('records'),
            'vendas_mes': vendas_mes.to_dict('records'), 'top_vendedores': top_vendedores.to_dict('records'),
            'filtros_aplicados': filtros
        })
        
    except Exception as e:
        print(f"Erro em /api/dados_principais: {e}")
        traceback.print_exc()
        return jsonify({'error': f'Erro interno do servidor: {str(e)}'}), 500

@app.route('/api/analise_detalhada', methods=['POST'])
def analise_detalhada():
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Nenhum dado recebido'}), 400

        filtros = data

        conn = get_connection()
        if not conn:
            return jsonify({'error': 'Não foi possível conectar ao banco de dados'}), 500

        query_base = "SELECT Status, Tip_Saida, Dat_Emissao, Vlr_TotalNota, Qtd_Itens, Cod_Cliente, Cod_Vendedor, Estado, Cidade FROM nfscb WHERE 1=1"
        params = []

        if filtros.get('data_inicio'):
            query_base += " AND Dat_Emissao >= CONVERT(datetime, ?, 120)"
            params.append(filtros['data_inicio'])
        if filtros.get('data_fim'):
            query_base += " AND Dat_Emissao <= CONVERT(datetime, ?, 120)"
            params.append(filtros['data_fim'])
        if filtros.get('estado') and filtros['estado'] != 'todos':
            query_base += " AND Estado = ?"
            params.append(filtros['estado'])
        if filtros.get('cidade') and filtros['cidade'] != 'todos':
            query_base += " AND Cidade = ?"
            params.append(filtros['cidade'])
        if filtros.get('vendedor') and filtros['vendedor'] != 'todos':
            query_base += " AND Cod_Vendedor = ?"
            params.append(filtros['vendedor'])
        
        with conn:
            df = pd.read_sql(query_base, conn, params=params)

        if df.empty:
            return jsonify({ 'status_notas': [], 'tipos_saida': [], 'top_clientes': [], 'taxa_cancelamento': 0, 'vendas_por_dia': [], 'distribuicao_valores': [] })
            
        df = converter_tipos_dados(df)

        status_notas = df['Status'].value_counts().reset_index()
        status_notas.columns = ['Status', 'Contagem']

        tipos_saida = df['Tip_Saida'].value_counts().reset_index()
        tipos_saida.columns = ['Tipo', 'Contagem']

        df_faturado = df[df['Status'] == 'F'].copy()
        top_clientes = df_faturado.groupby('Cod_Cliente').agg(
            Qtd_Compras=('Cod_Cliente', 'size'),
            Total_Gasto=('Vlr_TotalNota', 'sum')
        ).reset_index().nlargest(10, 'Total_Gasto')
        top_clientes['Ticket_Medio'] = top_clientes['Total_Gasto'] / top_clientes['Qtd_Compras']

        total_cancelado = df[df['Status'] == 'C'].shape[0]
        total_geral = len(df)
        taxa_cancelamento = (total_cancelado / total_geral) * 100 if total_geral > 0 else 0

        df_faturado['Dat_Emissao'] = pd.to_datetime(df_faturado['Dat_Emissao'])
        vendas_por_dia = df_faturado.set_index('Dat_Emissao').resample('D')['Vlr_TotalNota'].sum().reset_index()
        vendas_por_dia.columns = ['Data', 'Total_Vendas']
        
        bins = [0, 100, 500, 1000, 5000, 10000, max(50000, df_faturado['Vlr_TotalNota'].max())]
        labels = ['0-100', '100-500', '500-1k', '1k-5k', '5k-10k', '10k+']
        df_faturado['Faixa_Valor'] = pd.cut(df_faturado['Vlr_TotalNota'], bins=bins, labels=labels, right=False)
        distribuicao_valores = df_faturado['Faixa_Valor'].value_counts().reset_index()
        distribuicao_valores.columns = ['Faixa', 'Contagem']

        return jsonify({
            'status_notas': status_notas.to_dict('records'),
            'tipos_saida': tipos_saida.to_dict('records'),
            'top_clientes': top_clientes.to_dict('records'),
            'taxa_cancelamento': taxa_cancelamento,
            'vendas_por_dia': vendas_por_dia.to_dict('records'),
            'distribuicao_valores': distribuicao_valores.to_dict('records')
        })

    except Exception as e:
        print(f"Erro em /api/analise_detalhada: {e}")
        traceback.print_exc()
        return jsonify({'error': str(e)}), 500

@app.route('/api/dados_mapa', methods=['POST'])
def dados_mapa():
    """Gera e retorna o HTML de um mapa de vendas, otimizado por tipo de filtro."""
    try:
        filtros = request.get_json()
        conn = get_connection()
        params = []
        
        # Lógica Condicional: Se nenhuma cidade específica for selecionada, agrupar por estado.
        if not filtros.get('cidade') or filtros.get('cidade') == 'todos':
            query = "SELECT Estado, Vlr_TotalNota FROM nfscb WHERE Status = 'F' AND Tip_Saida = 'V' AND Estado IS NOT NULL"
            if filtros.get('data_inicio'):
                query += " AND Dat_Emissao >= CONVERT(datetime, ?, 120)"
                params.append(filtros['data_inicio'])
            if filtros.get('data_fim'):
                query += " AND Dat_Emissao <= CONVERT(datetime, ?, 120)"
                params.append(filtros['data_fim'])
            
            with conn:
                df = pd.read_sql(query, conn, params=params)

            if df.empty: return "<h4>Nenhum dado encontrado para os filtros.</h4>"

            df = converter_tipos_dados(df)
            vendas_por_estado = df.groupby('Estado')['Vlr_TotalNota'].sum().reset_index()
            mapa = folium.Map(location=[-14.2350, -51.9253], zoom_start=4)
            
            # Coordenadas pré-definidas para agilidade
            coordenadas_estados = { 'AC': [-9.97, -67.81], 'AL': [-9.66, -35.73], 'AP': [0.03, -51.06], 'AM': [-3.11, -60.02], 'BA': [-12.97, -38.50], 'CE': [-3.73, -38.52], 'DF': [-15.79, -47.88], 'ES': [-20.31, -40.33], 'GO': [-16.68, -49.26], 'MA': [-2.53, -44.30], 'MT': [-15.60, -56.09], 'MS': [-20.44, -54.64], 'MG': [-19.92, -43.93], 'PA': [-1.45, -48.49], 'PB': [-7.12, -34.86], 'PR': [-25.42, -49.27], 'PE': [-8.05, -34.88], 'PI': [-5.09, -42.80], 'RJ': [-22.90, -43.17], 'RN': [-5.79, -35.20], 'RS': [-30.03, -51.22], 'RO': [-8.76, -63.90], 'RR': [2.82, -60.67], 'SC': [-27.59, -48.54], 'SP': [-23.55, -46.63], 'SE': [-10.94, -37.07], 'TO': [-10.20, -48.33] }

            for _, row in vendas_por_estado.iterrows():
                if row['Estado'] in coordenadas_estados:
                    folium.CircleMarker(location=coordenadas_estados[row['Estado']], radius=5 + (row['Vlr_TotalNota'] / vendas_por_estado['Vlr_TotalNota'].max()) * 20, popup=f"<strong>{row['Estado']}</strong><br>Vendas: R$ {row['Vlr_TotalNota']:,.2f}", color='#3498db', fill=True, fill_color='#3498db').add_to(mapa)
            
            return mapa._repr_html_()

        # Lógica Original: Se uma cidade for selecionada, busca por bairro (mais lento, porém detalhado)
        else:
            query = "SELECT Estado, Cidade, Bairro, Vlr_TotalNota FROM nfscb WHERE Status = 'F' AND Tip_Saida = 'V'"
            if filtros.get('data_inicio'):
                query += " AND Dat_Emissao >= CONVERT(datetime, ?, 120)"
                params.append(filtros['data_inicio'])
            if filtros.get('data_fim'):
                query += " AND Dat_Emissao <= CONVERT(datetime, ?, 120)"
                params.append(filtros['data_fim'])
            query += " AND Cidade = ?"
            params.append(filtros['cidade'])
            if filtros.get('bairro'):
                query += " AND Bairro LIKE ?"
                params.append(f"%{filtros['bairro']}%")

            with conn:
                df = pd.read_sql(query, conn, params=params)

            if df.empty: return "<h4>Nenhum dado encontrado para os filtros.</h4>"

            df = converter_tipos_dados(df)
            locais_vendas = df.groupby(['Estado', 'Cidade', 'Bairro']).agg(Total_Vendas=('Vlr_TotalNota', 'sum')).reset_index()
            
            map_center = [-14.2350, -51.9253]; zoom_start = 12
            loc_cidade = geocode(f"{filtros['cidade']}, Brazil")
            if loc_cidade: map_center = [loc_cidade.latitude, loc_cidade.longitude]
            
            mapa = folium.Map(location=map_center, zoom_start=zoom_start, tiles="cartodbpositron")

            for _, row in locais_vendas.iterrows():
                address = f"{row['Bairro'] if pd.notna(row['Bairro']) else ''}, {row['Cidade']}, {row['Estado']}".strip(", ")
                location = location_cache.get(address) or geocode(address)
                location_cache[address] = location
                if location:
                    folium.Marker([location.latitude, location.longitude], popup=f"<strong>{address}</strong><br>Vendas: R$ {row['Total_Vendas']:,.2f}", icon=folium.Icon(color='blue', icon='dollar-sign', prefix='fa')).add_to(mapa)

            return mapa._repr_html_()

    except Exception as e:
        print(f"Erro em /api/dados_mapa: {e}")
        traceback.print_exc()
        return f"<h3>Ocorreu um erro ao gerar o mapa: {e}</h3>", 500

# --- EXECUÇÃO DO APLICATIVO ---
if __name__ == '__main__':
    if not os.path.exists('templates'):
        os.makedirs('templates')
    app.run(debug=True, host='0.0.0.0', port=5000)

