from flask import Flask, render_template, jsonify, request
import pyodbc
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import folium
from folium.plugins import HeatMap
import json
from collections import Counter
import numpy as np
import os
from datetime import datetime, timedelta

app = Flask(__name__)

# Configuração da conexão com o banco de dados
def get_connection():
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

# Função para converter datas para formato SQL Server
def formatar_data_sql(data_str):
    """Converte data no formato YYYY-MM-DD para datetime"""
    try:
        if data_str:
            return datetime.strptime(data_str, '%Y-%m-%d')
        return None
    except Exception as e:
        print(f"Erro ao formatar data {data_str}: {e}")
        return None

# Função para converter tipos de dados do DataFrame
def converter_tipos_dados(df):
    """Converte colunas para os tipos de dados corretos"""
    try:
        # Fazer uma cópia do DataFrame
        df_convertido = df.copy()
        
        # Converter colunas numéricas - tratamento mais robusto
        colunas_numericas = ['Vlr_TotalNota', 'Vlr_IcmsNor', 'Vlr_Ipi', 'Qtd_Itens', 'Qtd_Peso']
        
        for coluna in colunas_numericas:
            if coluna in df_convertido.columns:
                # Primeiro converter para string e depois para numérico
                df_convertido[coluna] = df_convertido[coluna].astype(str)
                # Remover caracteres não numéricos exceto ponto decimal
                df_convertido[coluna] = df_convertido[coluna].str.replace('[^\d.]', '', regex=True)
                # Converter para numérico
                df_convertido[coluna] = pd.to_numeric(df_convertido[coluna], errors='coerce')
        
        print("Tipos de dados após conversão:")
        for coluna in df_convertido.columns:
            print(f"  {coluna}: {df_convertido[coluna].dtype}")
            
        return df_convertido
    except Exception as e:
        print(f"Erro ao converter tipos de dados: {e}")
        return df

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/dashboard')
def dashboard():
    return render_template('dashboard.html')

@app.route('/analise')
def analise():
    return render_template('analise.html')

@app.route('/api/filtros')
def get_filtros():
    try:
        conn = get_connection()
        if not conn:
            return jsonify({'error': 'Não foi possível conectar ao banco de dados'}), 500
        
        # Buscar datas disponíveis
        query_datas = """
        SELECT 
            MIN(Dat_Emissao) as data_inicio,
            MAX(Dat_Emissao) as data_fim
        FROM nfscb 
        WHERE Status = 'F' AND Tip_Saida = 'V'
        """
        
        # Buscar estados disponíveis
        query_estados = """
        SELECT DISTINCT Estado
        FROM nfscb 
        WHERE Estado IS NOT NULL AND Estado != ''
        ORDER BY Estado
        """
        
        # Buscar cidades disponíveis
        query_cidades = """
        SELECT DISTINCT Cidade
        FROM nfscb 
        WHERE Cidade IS NOT NULL AND Cidade != ''
        ORDER BY Cidade
        """
        
        # Buscar vendedores disponíveis
        query_vendedores = """
        SELECT DISTINCT Cod_Vendedor
        FROM nfscb 
        WHERE Cod_Vendedor IS NOT NULL AND Cod_Vendedor != ''
        ORDER BY Cod_Vendedor
        """
        
        # Executar queries usando pandas com tratamento de erro
        try:
            df_datas = pd.read_sql(query_datas, conn)
            df_estados = pd.read_sql(query_estados, conn)
            df_cidades = pd.read_sql(query_cidades, conn)
            df_vendedores = pd.read_sql(query_vendedores, conn)
        except Exception as e:
            print(f"Erro nas queries: {e}")
            # Retornar dados padrão em caso de erro
            df_datas = pd.DataFrame({
                'data_inicio': [datetime.now() - timedelta(days=365)],
                'data_fim': [datetime.now()]
            })
            df_estados = pd.DataFrame({'Estado': []})
            df_cidades = pd.DataFrame({'Cidade': []})
            df_vendedores = pd.DataFrame({'Cod_Vendedor': []})
        
        conn.close()
        
        # Tratar datas
        data_inicio = df_datas['data_inicio'].iloc[0] if not df_datas.empty and not pd.isna(df_datas['data_inicio'].iloc[0]) else datetime.now() - timedelta(days=365)
        data_fim = df_datas['data_fim'].iloc[0] if not df_datas.empty and not pd.isna(df_datas['data_fim'].iloc[0]) else datetime.now()
        
        return jsonify({
            'datas': {
                'inicio': data_inicio.strftime('%Y-%m-%d'),
                'fim': data_fim.strftime('%Y-%m-%d')
            },
            'estados': df_estados['Estado'].tolist() if not df_estados.empty else [],
            'cidades': df_cidades['Cidade'].tolist() if not df_cidades.empty else [],
            'vendedores': df_vendedores['Cod_Vendedor'].tolist() if not df_vendedores.empty else []
        })
        
    except Exception as e:
        print(f"Erro geral em /api/filtros: {e}")
        return jsonify({
            'error': str(e),
            'datas': {
                'inicio': (datetime.now() - timedelta(days=365)).strftime('%Y-%m-%d'),
                'fim': datetime.now().strftime('%Y-%m-%d')
            },
            'estados': [],
            'cidades': [],
            'vendedores': []
        }), 500

@app.route('/api/dados_principais', methods=['POST'])
def dados_principais():
    try:
        data = request.get_json()
        if not data:
            return jsonify({'error': 'Nenhum dado recebido'}), 400
            
        filtro_data_inicio = data.get('data_inicio')
        filtro_data_fim = data.get('data_fim')
        filtro_estado = data.get('estado')
        filtro_cidade = data.get('cidade')
        filtro_vendedor = data.get('vendedor')
        
        print(f"Filtros recebidos: {data}")
        
        conn = get_connection()
        if not conn:
            return jsonify({'error': 'Não foi possível conectar ao banco de dados'}), 500
        
        # Construir query com filtros - usando CONVERT para garantir formato de data correto
        query_base = """
        SELECT 
            Status,
            Tip_Saida,
            Dat_Emissao,
            Vlr_TotalNota,
            Cidade,
            Estado,
            Bairro,
            Endereco,
            Cod_Cliente,
            Cod_Vendedor,
            Vlr_IcmsNor,
            Vlr_Ipi,
            Qtd_Itens,
            Qtd_Peso
        FROM nfscb 
        WHERE Status = 'F' AND Tip_Saida = 'V'
        """
        
        params = []
        
        # Adicionar filtros com CONVERT para garantir formato de data correto
        if filtro_data_inicio:
            query_base += " AND Dat_Emissao >= CONVERT(datetime, ?, 120)"
            # Converter para formato datetime do Python
            data_inicio_dt = formatar_data_sql(filtro_data_inicio)
            params.append(data_inicio_dt if data_inicio_dt else filtro_data_inicio)
        else:
            # Data padrão: últimos 12 meses
            data_default = (datetime.now() - timedelta(days=365)).strftime('%Y-%m-%d')
            query_base += " AND Dat_Emissao >= CONVERT(datetime, ?, 120)"
            params.append(data_default)
            
        if filtro_data_fim:
            query_base += " AND Dat_Emissao <= CONVERT(datetime, ?, 120)"
            data_fim_dt = formatar_data_sql(filtro_data_fim)
            params.append(data_fim_dt if data_fim_dt else filtro_data_fim)
            
        if filtro_estado and filtro_estado != 'todos':
            query_base += " AND Estado = ?"
            params.append(filtro_estado)
            
        if filtro_cidade and filtro_cidade != 'todos':
            query_base += " AND Cidade = ?"
            params.append(filtro_cidade)
            
        if filtro_vendedor and filtro_vendedor != 'todos':
            query_base += " AND Cod_Vendedor = ?"
            params.append(filtro_vendedor)
        
        print(f"Query: {query_base}")
        print(f"Params: {params}")
        
        try:
            # Usar cursor diretamente para melhor controle
            cursor = conn.cursor()
            cursor.execute(query_base, params)
            
            # Buscar resultados e criar DataFrame manualmente
            columns = [column[0] for column in cursor.description]
            results = cursor.fetchall()
            df = pd.DataFrame.from_records(results, columns=columns)
            
            print(f"Dados encontrados: {len(df)} registros")
            print("Tipos de dados originais:")
            for coluna in df.columns:
                print(f"  {coluna}: {df[coluna].dtype}")
            
        except Exception as e:
            print(f"Erro na query: {e}")
            conn.close()
            return jsonify({'error': f'Erro na consulta SQL: {str(e)}'}), 500
        
        conn.close()
        
        if df.empty:
            print("Nenhum dado encontrado para os filtros aplicados")
            return jsonify({
                'total_vendas': 0,
                'total_notas': 0,
                'ticket_medio': 0,
                'top_cidades': [],
                'vendas_estado': [],
                'vendas_mes': [],
                'top_vendedores': [],
                'filtros_aplicados': {
                    'data_inicio': filtro_data_inicio,
                    'data_fim': filtro_data_fim,
                    'estado': filtro_estado,
                    'cidade': filtro_cidade,
                    'vendedor': filtro_vendedor
                }
            })
        
        # Converter tipos de dados
        df = converter_tipos_dados(df)
        
        # Análises principais
        total_vendas = df['Vlr_TotalNota'].sum()
        total_notas = len(df)
        ticket_medio = total_vendas / total_notas if total_notas > 0 else 0
        
        print(f"Total vendas: {total_vendas}")
        print(f"Total notas: {total_notas}")
        print(f"Ticket médio: {ticket_medio}")
        
        # Função auxiliar para garantir conversão numérica em agrupamentos
        def processar_agrupamento(df, coluna_agrupamento, coluna_valor):
            try:
                resultado = df.groupby(coluna_agrupamento)[coluna_valor].agg(['sum', 'count']).reset_index()
                resultado.columns = [coluna_agrupamento, 'Total_Vendas', 'Qtd_Notas']
                
                # Garantir que Total_Vendas seja numérico
                resultado['Total_Vendas'] = pd.to_numeric(resultado['Total_Vendas'], errors='coerce')
                
                return resultado
            except Exception as e:
                print(f"Erro no agrupamento de {coluna_agrupamento}: {e}")
                return pd.DataFrame(columns=[coluna_agrupamento, 'Total_Vendas', 'Qtd_Notas'])
        
        # Vendas por cidade
        vendas_cidade = processar_agrupamento(df, 'Cidade', 'Vlr_TotalNota')
        top_cidades = vendas_cidade.nlargest(10, 'Total_Vendas') if not vendas_cidade.empty else pd.DataFrame()
        print(f"Top cidades encontradas: {len(top_cidades)}")
        
        # Vendas por estado
        vendas_estado = processar_agrupamento(df, 'Estado', 'Vlr_TotalNota')
        print(f"Estados encontrados: {len(vendas_estado)}")
        
        # Vendas por mês
        try:
            df['Dat_Emissao'] = pd.to_datetime(df['Dat_Emissao'], errors='coerce')
            df = df.dropna(subset=['Dat_Emissao'])  # Remover linhas com datas inválidas
            
            df['Mes_Ano'] = df['Dat_Emissao'].dt.to_period('M')
            vendas_mes = df.groupby('Mes_Ano')['Vlr_TotalNota'].agg(['sum', 'count']).reset_index()
            vendas_mes.columns = ['Mes_Ano', 'Total_Vendas', 'Qtd_Notas']
            
            # Garantir que Total_Vendas seja numérico
            vendas_mes['Total_Vendas'] = pd.to_numeric(vendas_mes['Total_Vendas'], errors='coerce')
            
            vendas_mes['Mes_Ano'] = vendas_mes['Mes_Ano'].astype(str)
            print(f"Meses encontrados: {len(vendas_mes)}")
        except Exception as e:
            print(f"Erro ao processar datas mensais: {e}")
            vendas_mes = pd.DataFrame(columns=['Mes_Ano', 'Total_Vendas', 'Qtd_Notas'])
        
        # Top vendedores
        vendas_vendedor = processar_agrupamento(df, 'Cod_Vendedor', 'Vlr_TotalNota')
        vendas_vendedor.columns = ['Vendedor', 'Total_Vendas', 'Qtd_Vendas']
        top_vendedores = vendas_vendedor.nlargest(10, 'Total_Vendas') if not vendas_vendedor.empty else pd.DataFrame()
        print(f"Top vendedores encontrados: {len(top_vendedores)}")
        
        # Converter para dict garantindo tipos numéricos
        def converter_para_dict_safe(df):
            if df.empty:
                return []
                
            records = []
            for _, row in df.iterrows():
                record = {}
                for col in df.columns:
                    value = row[col]
                    # Converter numpy types para Python natives
                    if pd.isna(value):
                        record[col] = None
                    elif hasattr(value, 'item'):  # Para numpy types
                        record[col] = value.item()
                    else:
                        record[col] = value
                records.append(record)
            return records
        
        response_data = {
            'total_vendas': float(total_vendas),
            'total_notas': int(total_notas),
            'ticket_medio': float(ticket_medio),
            'top_cidades': converter_para_dict_safe(top_cidades),
            'vendas_estado': converter_para_dict_safe(vendas_estado),
            'vendas_mes': converter_para_dict_safe(vendas_mes),
            'top_vendedores': converter_para_dict_safe(top_vendedores),
            'filtros_aplicados': {
                'data_inicio': filtro_data_inicio,
                'data_fim': filtro_data_fim,
                'estado': filtro_estado,
                'cidade': filtro_cidade,
                'vendedor': filtro_vendedor
            }
        }
        
        print("Dados processados com sucesso!")
        return jsonify(response_data)
        
    except Exception as e:
        print(f"Erro geral em /api/dados_principais: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({'error': f'Erro interno do servidor: {str(e)}'}), 500

# ... (mantenha o resto do código das outras rotas)

if __name__ == '__main__':
    # Criar diretório templates se não existir
    if not os.path.exists('templates'):
        os.makedirs('templates')
    
    print("=" * 60)
    print("Dashboard NFSCB - Sistema de Análise de Vendas")
    print("=" * 60)
    print("Rotas disponíveis:")
    print("  • http://localhost:5000/ - Página inicial")
    print("  • http://localhost:5000/dashboard - Dashboard principal")
    print("  • http://localhost:5000/analise - Análise detalhada")
    print("  • http://localhost:5000/mapa - Mapa de vendas")
    print("  • http://localhost:5000/api/teste_conexao - Teste de conexão")
    print("=" * 60)
    
    # Testar conexão inicial
    try:
        conn = get_connection()
        if conn:
            print("✅ Conexão com o banco de dados: OK")
            
            # Testar consulta simples
            cursor = conn.cursor()
            cursor.execute("SELECT TOP 1 Dat_Emissao FROM nfscb WHERE Dat_Emissao IS NOT NULL")
            resultado = cursor.fetchone()
            if resultado:
                print(f"✅ Exemplo de data no banco: {resultado[0]}")
            else:
                print("ℹ️  Nenhuma data encontrada para teste")
            
            conn.close()
        else:
            print("❌ Conexão com o banco de dados: FALHA")
    except Exception as e:
        print(f"❌ Erro na conexão com o banco: {e}")
    
    app.run(debug=True, host='0.0.0.0', port=5000)