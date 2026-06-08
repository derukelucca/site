from flask import Flask, render_template, request, jsonify, redirect, url_for, session
import json
import threading
from datetime import datetime, timedelta, timezone
from collections import defaultdict
app = Flask(__name__)
app.secret_key = 'segredo'
lock = threading.Lock()

# Define timezone UTC-3 (horário de Brasília fixo)
brasilia_tz = timezone(timedelta(hours=-3))

def ler_arquivo(nome):
    try:
        with open("./static/" + nome, 'r', encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        if nome.endswith('.json'):
            return {} if 'rodada_atual' in nome else []
        return []

def salvar_arquivo(nome, dados):
    with open("./static/" + nome, 'w', encoding='utf-8') as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)

@app.route('/')
def index():
    usuarios = ler_arquivo('usuarios.json')
    jogos = ler_arquivo('jogos.json')
    apostas = ler_arquivo('apostas.json')
    rodada_atual_data = ler_arquivo('rodada_atual.json')
    rodada_atual = rodada_atual_data.get('rodada', 1) if isinstance(rodada_atual_data, dict) else 1
    resultados = ler_arquivo('resultados.json')

    jogos_rodada = [j for j in jogos if j['rodada'] == rodada_atual]
    agora = datetime.now(brasilia_tz)
    for j in jogos_rodada:
        dt = datetime.strptime(j['data_jogo'], '%Y-%m-%d %H:%M')
        dt = dt.replace(tzinfo=brasilia_tz)
        j['pode_apostar'] = agora < dt
        res = next((r for r in resultados if r['jogo_id'] == j['id']), None)
        if res:
            j['placar_time_casa'] = res['placar_casa']
            j['placar_time_fora'] = res['placar_fora']
        else:
            j['placar_time_casa'] = None
            j['placar_time_fora'] = None

    jogos_rodada.sort(key=lambda j: datetime.strptime(j['data_jogo'], '%Y-%m-%d %H:%M'))

    apostas_usuario_jogo = {}
    for a in apostas:
        key = json.dumps([a['usuario'], a['jogo_id']])
        apostas_usuario_jogo[key] = a

    usuario_atual = usuarios[0]['nome'] if usuarios else ''
    return render_template('index.html',
                           usuarios=usuarios,
                           usuario_atual=usuario_atual,
                           jogos=jogos_rodada,
                           apostas=apostas_usuario_jogo,
                           rodada=rodada_atual)

@app.route('/apostar', methods=['POST'])
def apostar():
    aposta = request.json
    if not aposta:
        return jsonify({'status': 'erro', 'mensagem': 'Dados inválidos'}), 400

    usuarios = ler_arquivo('usuarios.json')
    if not any(u['nome'] == aposta.get('usuario') for u in usuarios):
        return jsonify({'status': 'erro', 'mensagem': 'Usuário inválido'}), 400

    jogo_id = aposta.get('jogo_id')
    jogos = ler_arquivo('jogos.json')
    jogo = next((j for j in jogos if j['id'] == jogo_id), None)
    if not jogo:
        return jsonify({'status': 'erro', 'mensagem': 'Jogo inválido'}), 400

    dt = datetime.strptime(jogo['data_jogo'], '%Y-%m-%d %H:%M')
    dt = dt.replace(tzinfo=brasilia_tz)

    if datetime.now(brasilia_tz) >= dt:
        return jsonify({'status': 'erro', 'mensagem': 'Não é possível apostar após o início do jogo'}), 400

    with lock:
        apostas = ler_arquivo('apostas.json')
        existente = next((a for a in apostas
                          if a['usuario'] == aposta['usuario'] and a['jogo_id'] == jogo_id), None)
        if existente:
            existente['placar_time_casa'] = aposta['placar_time_casa']
            existente['placar_time_fora'] = aposta['placar_time_fora']
        else:
            apostas.append(aposta)
        salvar_arquivo('apostas.json', apostas)

    return jsonify({'status': 'sucesso'})

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        if request.form.get('senha') == 'dede123':
            session['admin'] = True
            return redirect(url_for('admin'))
        return 'Senha incorreta'
    return render_template('admin_login.html')

@app.route('/admin', methods=['GET', 'POST'])
def admin():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))

    jogos = ler_arquivo('jogos.json')
    resultados = ler_arquivo('resultados.json')
    rodada_atual_data = ler_arquivo('rodada_atual.json')
    rodada_atual = rodada_atual_data.get('rodada', 1)

    if request.method == 'POST':
        if 'rodada_atual' in request.form:
            nova = int(request.form['rodada_atual'])
            salvar_arquivo('rodada_atual.json', {'rodada': nova})
            rodada_atual = nova

        for j in jogos:
            id_str = str(j['id'])
            pc = request.form.get(f'casa_{id_str}')
            pf = request.form.get(f'fora_{id_str}')
            if pc and pf:
                try:
                    pc_i = int(pc)
                    pf_i = int(pf)
                except ValueError:
                    continue
                resultados = [r for r in resultados if r['jogo_id'] != j['id']]
                resultados.append({'jogo_id': j['id'], 'placar_casa': pc_i, 'placar_fora': pf_i})
        salvar_arquivo('resultados.json', resultados)
        return redirect(url_for('admin'))

    jogos.sort(key=lambda j: datetime.strptime(j['data_jogo'], '%Y-%m-%d %H:%M'))
    return render_template('admin.html',
                           jogos=jogos,
                           resultados=resultados,
                           rodada_atual=rodada_atual)

@app.route('/admin/jogo/novo', methods=['GET', 'POST'])
def admin_jogo_novo():
    if not session.get('admin'):
        return redirect(url_for('admin_login'))

    if request.method == 'POST':
        rodada = int(request.form['rodada'])
        casa = request.form['time_casa_nome']
        fora = request.form['time_fora_nome']
        data = request.form['data_jogo']
        jogos = ler_arquivo('jogos.json')
        novo_id = max((j['id'] for j in jogos), default=0) + 1
        jogos.append({'id': novo_id, 'rodada': rodada, 'time_casa_nome': casa, 'time_fora_nome': fora, 'data_jogo': data})
        salvar_arquivo('jogos.json', jogos)
        return redirect(url_for('admin'))

    return render_template('admin_novo_jogo.html')

@app.route('/ranking')
def ranking():
    apostas = ler_arquivo('apostas.json')
    resultados = ler_arquivo('resultados.json')
    placares = {r['jogo_id']: r for r in resultados}

    pontos = {}
    for a in apostas:
        res = placares.get(a['jogo_id'])
        if not res:
            continue
        pts = pontos.get(a['usuario'], 0)
        if a['placar_time_casa'] == res['placar_casa'] and a['placar_time_fora'] == res['placar_fora']:
            pts += 5
        else:
            real = (res['placar_casa'] > res['placar_fora']) - (res['placar_casa'] < res['placar_fora'])
            palpite = (a['placar_time_casa'] > a['placar_time_fora']) - (a['placar_time_casa'] < a['placar_time_fora'])
            if real == palpite:
                pts += 3
        pontos[a['usuario']] = pts

    agrupado = defaultdict(list)
    for usuario, ponto in pontos.items():
        agrupado[ponto].append(usuario)

    ranking_agrupado = [
        {"pontos": p, "usuarios": sorted(usrs)} for p, usrs in sorted(agrupado.items(), key=lambda x: -x[0])
    ]

    return render_template('ranking.html', ranking=ranking_agrupado)

if __name__ == '__main__':
    app.run(host="0.0.0.0", port=80, debug=True)

