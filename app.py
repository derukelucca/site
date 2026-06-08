from flask import Flask, render_template, request, jsonify, redirect, url_for, session
import json
import os
import threading
from datetime import datetime, timedelta, timezone
from collections import defaultdict
from dotenv import load_dotenv
from postgrest.exceptions import APIError
from supabase import create_client

load_dotenv()

app = Flask(__name__)
app.secret_key = os.environ.get('FLASK_SECRET_KEY', 'segredo')
lock = threading.Lock()

# Define timezone UTC-3 (horário de Brasília fixo)
brasilia_tz = timezone(timedelta(hours=-3))

SUPABASE_URL = os.environ.get('SUPABASE_URL')
SUPABASE_KEY = os.environ.get('SUPABASE_SERVICE_ROLE_KEY') or os.environ.get('SUPABASE_KEY')
supabase = create_client(SUPABASE_URL, SUPABASE_KEY) if SUPABASE_URL and SUPABASE_KEY else None


def _parse_response(resultado):
    """Normalize different response shapes from supabase client.
    Returns tuple (data, error).
    """
    if resultado is None:
        return None, 'no response'
    # object with .data attribute
    if hasattr(resultado, 'data'):
        data = getattr(resultado, 'data')
        error = getattr(resultado, 'error', None)
        return data, error
    # dict-like
    if isinstance(resultado, dict):
        return resultado.get('data'), resultado.get('error')
    # try json() method
    if hasattr(resultado, 'json'):
        try:
            j = resultado.json()
            if isinstance(j, dict):
                return j.get('data'), j.get('error')
        except Exception:
            pass
    # fallback: try attribute access commonly present
    data = getattr(resultado, 'data', None)
    error = getattr(resultado, 'error', None)
    return data, error


def from_json(nome):
    with open("./static/" + nome, 'r', encoding='utf-8') as f:
        return json.load(f)


def to_json(nome, dados):
    with open("./static/" + nome, 'w', encoding='utf-8') as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)


def db_select(table, filters=None, single=False, order_by=None):
    if not supabase:
        raise RuntimeError('Supabase is not configured')
    query = supabase.table(table).select('*')
    if filters:
        for chave, valor in filters.items():
            query = query.eq(chave, valor)
    if order_by:
        query = query.order(order_by)
    if single:
        query = query.single()
    try:
        resultado = query.execute()
    except APIError as e:
        # PostgREST raises an error when .single() finds 0 rows
        # e.args[0] may be a dict with 'code'
        args0 = e.args[0] if e.args else None
        code = args0.get('code') if isinstance(args0, dict) else None
        msg = str(e)
        if code == 'PGRST116' or 'Cannot coerce the result to a single JSON object' in msg:
            return None
        raise
    data, error = _parse_response(resultado)
    if error:
        # error may be dict/object; stringify
        raise RuntimeError(error if isinstance(error, str) else str(error))
    return data


def db_insert(table, linha):
    if not supabase:
        raise RuntimeError('Supabase is not configured')
    resultado = supabase.table(table).insert(linha).execute()
    data, error = _parse_response(resultado)
    if error:
        raise RuntimeError(error if isinstance(error, str) else str(error))
    return data


def db_update(table, linha, filters):
    if not supabase:
        raise RuntimeError('Supabase is not configured')
    query = supabase.table(table).update(linha)
    for chave, valor in filters.items():
        query = query.eq(chave, valor)
    resultado = query.execute()
    data, error = _parse_response(resultado)
    if error:
        raise RuntimeError(error if isinstance(error, str) else str(error))
    return data


def fetch_usuarios():
    if supabase:
        return db_select('usuarios', order_by='nome') or []
    return from_json('usuarios.json')


def fetch_jogos():
    if supabase:
        return db_select('jogos', order_by='data_jogo') or []
    return from_json('jogos.json')


def fetch_apostas():
    if supabase:
        data = db_select('apostas') or []
        # normalize possible column name differences (e.g. 'usuarios' vs 'usuario')
        normalized = []
        for r in data:
            if isinstance(r, dict):
                if 'usuario' not in r and 'usuarios' in r:
                    r['usuario'] = r.get('usuarios')
                # ensure jogo_id is int when possible
                if 'jogo_id' in r:
                    try:
                        r['jogo_id'] = int(r['jogo_id'])
                    except Exception:
                        pass
            normalized.append(r)
        return normalized
    return from_json('apostas.json')


def fetch_resultados():
    if supabase:
        return db_select('resultados') or []
    return from_json('resultados.json')


def fetch_rodada_atual():
    if supabase:
        resultado = db_select('rodada_atual', filters={'id': 1}, single=True)
        return resultado.get('rodada', 1) if resultado else 1
    rodada_atual = from_json('rodada_atual.json')
    return rodada_atual.get('rodada', 1) if isinstance(rodada_atual, dict) else 1


def save_rodada_atual(rodada):
    if supabase:
        existente = db_select('rodada_atual', filters={'id': 1}) or []
        if existente:
            db_update('rodada_atual', {'rodada': rodada}, {'id': 1})
        else:
            db_insert('rodada_atual', {'id': 1, 'rodada': rodada})
        return
    to_json('rodada_atual.json', {'rodada': rodada})


def save_resultados(resultados):
    if supabase:
        for resultado in resultados:
            existente = db_select('resultados', filters={'jogo_id': resultado['jogo_id']}) or []
            if existente:
                db_update('resultados',
                          {'placar_casa': resultado['placar_casa'], 'placar_fora': resultado['placar_fora']},
                          {'jogo_id': resultado['jogo_id']})
            else:
                db_insert('resultados', resultado)
        return
    to_json('resultados.json', resultados)


def save_aposta(aposta):
    if supabase:
        existente = db_select('apostas', filters={'usuario': aposta['usuario'], 'jogo_id': aposta['jogo_id']}) or []
        if existente:
            db_update('apostas',
                      {'placar_time_casa': aposta['placar_time_casa'], 'placar_time_fora': aposta['placar_time_fora']},
                      {'usuario': aposta['usuario'], 'jogo_id': aposta['jogo_id']})
        else:
            db_insert('apostas', aposta)
        return

    apostas = from_json('apostas.json')
    existente = next((a for a in apostas if a['usuario'] == aposta['usuario'] and a['jogo_id'] == aposta['jogo_id']), None)
    if existente:
        existente['placar_time_casa'] = aposta['placar_time_casa']
        existente['placar_time_fora'] = aposta['placar_time_fora']
    else:
        apostas.append(aposta)
    to_json('apostas.json', apostas)


def save_jogo(jogo):
    if supabase:
        db_insert('jogos', jogo)
        return
    jogos = from_json('jogos.json')
    jogos.append(jogo)
    to_json('jogos.json', jogos)


# API endpoints to serve data (used by client-side JS)
@app.route('/data/usuarios')
def data_usuarios():
    try:
        return jsonify(fetch_usuarios())
    except Exception as e:
        return jsonify([])


@app.route('/data/jogos')
def data_jogos():
    try:
        return jsonify(fetch_jogos())
    except Exception:
        return jsonify([])


@app.route('/data/apostas')
def data_apostas():
    try:
        return jsonify(fetch_apostas())
    except Exception:
        return jsonify([])


@app.route('/data/resultados')
def data_resultados():
    try:
        return jsonify(fetch_resultados())
    except Exception:
        return jsonify([])


@app.route('/data/rodada_atual')
def data_rodada_atual():
    try:
        return jsonify({'rodada': fetch_rodada_atual()})
    except Exception:
        return jsonify({'rodada': 1})


@app.route('/')
def index():
    usuarios = fetch_usuarios()
    jogos = fetch_jogos()
    apostas = fetch_apostas()
    rodada_atual = fetch_rodada_atual()
    resultados = fetch_resultados()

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

    usuarios = fetch_usuarios()
    if not any(u['nome'] == aposta.get('usuario') for u in usuarios):
        return jsonify({'status': 'erro', 'mensagem': 'Usuário inválido'}), 400

    jogo_id = aposta.get('jogo_id')
    jogos = fetch_jogos()
    jogo = next((j for j in jogos if j['id'] == jogo_id), None)
    if not jogo:
        return jsonify({'status': 'erro', 'mensagem': 'Jogo inválido'}), 400

    dt = datetime.strptime(jogo['data_jogo'], '%Y-%m-%d %H:%M')
    dt = dt.replace(tzinfo=brasilia_tz)

    if datetime.now(brasilia_tz) >= dt:
        return jsonify({'status': 'erro', 'mensagem': 'Não é possível apostar após o início do jogo'}), 400

    with lock:
        save_aposta(aposta)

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

    jogos = fetch_jogos()
    resultados = fetch_resultados()
    rodada_atual = fetch_rodada_atual()

    if request.method == 'POST':
        if 'rodada_atual' in request.form:
            nova = int(request.form['rodada_atual'])
            save_rodada_atual(nova)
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
        save_resultados(resultados)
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
        jogos = fetch_jogos()
        novo_id = max((j['id'] for j in jogos), default=0) + 1
        save_jogo({'id': novo_id, 'rodada': rodada, 'time_casa_nome': casa, 'time_fora_nome': fora, 'data_jogo': data})
        return redirect(url_for('admin'))

    return render_template('admin_novo_jogo.html')


@app.route('/ranking')
def ranking():
    apostas = fetch_apostas()
    resultados = fetch_resultados()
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

