#!/usr/bin/env python3
"""
Avisa por email quando aparece um novo leilão/venda de bens penhorados em
Paredes de Coura.

Avisa de duas coisas: leilões novos e alterações aos que já conhece
(sobretudo o lance atual e a data de fecho).

Fontes:
  • Finanças, via pesquisabenspenhorados.com  (fonte_financas.py)
  • e-leiloes.pt, execuções judiciais         (fonte_eleiloes.py)
  • Leilosoc, leiloeira privada               (fonte_leilosoc.py)
  • Citius, registo oficial das vendas        (fonte_citius.py)

Cada fonte tem o seu espaço próprio no seen.json, para que os IDs não colidam.
"""

import argparse
import json
import os
import smtplib
import sys
from datetime import datetime, timezone
from email.message import EmailMessage

import fonte_citius
import fonte_eleiloes
import fonte_financas
import fonte_leilosoc
from comum import CONCELHO, TIMEOUT, ScrapeError

FONTES = [fonte_financas, fonte_eleiloes, fonte_leilosoc, fonte_citius]

# Campos cuja mudança vale um aviso. O resto (descrição reformatada, morada
# corrigida) muda sem consequência prática e só daria ruído.
CAMPOS_VIGIADOS = [
    ("valor", "Valor base"),
    ("data_fim", "Data"),
    ("Lance atual", "Lance atual"),
    ("Valor mínimo", "Valor mínimo"),
    ("Licitação inicial", "Licitação inicial"),
    ("Modalidade", "Modalidade"),
    ("Estado", "Estado"),
]
RAIZ = os.path.dirname(os.path.abspath(__file__))
SEEN_FILE = os.path.join(RAIZ, "seen.json")
ENV_FILE = os.path.join(RAIZ, ".env")


def carregar_env():
    """
    Lê o .env local (fora do git) para as execuções no Mac. No GitHub Actions
    este ficheiro não existe e os valores vêm dos secrets.

    É feito aqui, e não com 'source' no shell, porque a password de aplicação do
    Google tem espaços e o shell tentava executar o segundo bloco como comando.
    """
    if not os.path.exists(ENV_FILE):
        return
    with open(ENV_FILE, encoding="utf-8") as ficheiro:
        for linha in ficheiro:
            linha = linha.strip()
            if not linha or linha.startswith("#") or "=" not in linha:
                continue
            chave, valor = linha.split("=", 1)
            # O ambiente manda: assim o CI nunca é sobreposto por um .env.
            os.environ.setdefault(chave.strip(), valor.strip().strip('"').strip("'"))


# --- Estado -----------------------------------------------------------------


FALHAS_ATE_AVISAR = 3


def avaliar_falhas(falhas):
    """
    Decide se uma fonte em baixo merece pôr o GitHub Actions a vermelho.

    Estes sites são do Estado e vão abaixo sozinhos de vez em quando — o
    citius.mj.pt responde 500 durante umas horas e depois volta. Avisar à
    primeira enchia a caixa de correio de "Run failed" que não queriam dizer
    nada, e com o tempo deixava de se olhar para eles. Por isso só se avisa
    quando a mesma fonte falha %d dias seguidos, que já não é soluço: ou o
    site mudou, ou está mesmo fora.

    Devolve o código de saída: 2 para avisar, 0 para deixar passar.
    """ % FALHAS_ATE_AVISAR
    if not falhas:
        return 0
    persistentes = [f for f in falhas if f[2] >= FALHAS_ATE_AVISAR]
    if persistentes:
        print(
            "Fonte(s) em baixo há %d dias ou mais: %s"
            % (
                FALHAS_ATE_AVISAR,
                ", ".join("%s (%d)" % (e, n) for e, _, n in persistentes),
            ),
            file=sys.stderr,
        )
        return 2
    print(
        "Fonte(s) em falha, mas ainda pode ser soluço: %s"
        % ", ".join("%s (%d de %d)" % (e, n, FALHAS_ATE_AVISAR) for e, _, n in falhas),
        file=sys.stderr,
    )
    return 0


def ler_estado():
    if not os.path.exists(SEEN_FILE):
        estado = {}
    else:
        with open(SEEN_FILE, encoding="utf-8") as ficheiro:
            estado = json.load(ficheiro)

    estado.setdefault("fontes", {})

    # Migração do formato antigo (só Finanças): {"itens": {...}}
    antigos = estado.pop("itens", None)
    if antigos:
        estado["fontes"].setdefault(fonte_financas.NOME, {"itens": {}})
        estado["fontes"][fonte_financas.NOME]["itens"].update(antigos)

    for modulo in FONTES:
        estado["fontes"].setdefault(modulo.NOME, {"itens": {}})
        estado["fontes"][modulo.NOME].setdefault("itens", {})
    return estado


def gravar_estado(estado):
    estado["atualizado_em"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with open(SEEN_FILE, "w", encoding="utf-8") as ficheiro:
        json.dump(estado, ficheiro, ensure_ascii=False, indent=2, sort_keys=True)
        ficheiro.write("\n")


# --- Email ------------------------------------------------------------------


def enviar_email(assunto, texto, html):
    utilizador = (os.environ.get("EMAIL_USER") or "").strip()
    # O Google mostra a password de aplicação em 4 blocos ("abcd efgh ijkl mnop"),
    # mas o SMTP recusa-a com espaços. Tirar os espaços evita esse engano.
    palavra_passe = (os.environ.get("EMAIL_PASS") or "").replace(" ", "").strip()
    destino = (os.environ.get("EMAIL_TO") or utilizador).strip()

    if not (utilizador and palavra_passe and destino):
        raise RuntimeError(
            "Faltam variáveis de ambiente EMAIL_USER / EMAIL_PASS / EMAIL_TO."
        )

    mensagem = EmailMessage()
    mensagem["Subject"] = assunto
    mensagem["From"] = utilizador
    mensagem["To"] = destino
    mensagem.set_content(texto)
    mensagem.add_alternative(html, subtype="html")

    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=TIMEOUT) as servidor:
        servidor.login(utilizador, palavra_passe)
        servidor.send_message(mensagem)
    return destino


def _campos(item):
    """Achata o item para comparação: campos de topo + os pares de 'extra'."""
    valores = dict(item.get("extra") or [])
    valores["valor"] = item.get("valor")
    valores["data_fim"] = item.get("data_fim")
    return valores


def comparar(antigo, novo):
    """Devolve [(rótulo, antes, depois)] para os campos vigiados que mudaram."""
    antes, depois = _campos(antigo), _campos(novo)
    mudancas = []
    for chave, rotulo in CAMPOS_VIGIADOS:
        anterior, atual = antes.get(chave), depois.get(chave)
        if anterior != atual and (anterior or atual):
            mudancas.append((rotulo, anterior or "—", atual or "—"))
    return mudancas


def _etiqueta(nome_fonte):
    for modulo in FONTES:
        if modulo.NOME == nome_fonte:
            return modulo.ETIQUETA
    return nome_fonte


def _bloco_html(item, mudancas=None):
    detalhes = "".join(
        "<b>%s:</b> %s<br>" % (rotulo, valor) for rotulo, valor in item["extra"]
    )
    aviso = ""
    if mudancas:
        aviso = (
            '<div style="background:#fff6e0;border-radius:6px;padding:10px;margin:0 0 10px;font-size:14px">'
            + "".join(
                "<b>%s:</b> <s>%s</s> &rarr; <b>%s</b><br>" % (rotulo, antes, depois)
                for rotulo, antes, depois in mudancas
            )
            + "</div>"
        )
    return """
        <div style="border:1px solid #ddd;border-radius:6px;padding:14px;margin-bottom:14px">
          <p style="margin:0 0 6px;color:#888;font-size:12px;text-transform:uppercase">{fonte}</p>
          <p style="margin:0 0 8px;font-size:16px;font-weight:600">{titulo}</p>
          {aviso}
          <p style="margin:0 0 10px;font-size:14px">{descricao}</p>
          <p style="margin:0;color:#555;font-size:14px">
            <b>Valor base:</b> {valor}<br>
            <b>{rotulo_data}:</b> {data_fim}<br>
            {detalhes}
            <b>Local:</b> {local}
          </p>
          <p style="margin:10px 0 0"><a href="{url}">Ver anúncio &raquo;</a></p>
        </div>
        """.format(
        fonte=_etiqueta(item["fonte"]),
        titulo=item["titulo"],
        aviso=aviso,
        descricao=item["descricao"] or "(sem descrição)",
        valor=item["valor"],
        rotulo_data=item["rotulo_data"],
        data_fim=item["data_fim"],
        detalhes=detalhes,
        local=item["local"],
        url=item["url"],
    )


def _linhas_texto(item, mudancas=None):
    linhas = ["• [%s] %s" % (_etiqueta(item["fonte"]), item["titulo"])]
    if mudancas:
        for rotulo, antes, depois in mudancas:
            linhas.append("  %s: %s -> %s" % (rotulo, antes, depois))
    if item["descricao"]:
        linhas.append("  %s" % item["descricao"][:400])
    linhas.append("  Valor base: %s" % item["valor"])
    linhas.append("  %s: %s" % (item["rotulo_data"], item["data_fim"]))
    for rotulo, valor in item["extra"]:
        linhas.append("  %s: %s" % (rotulo, valor))
    linhas.append("  %s" % item["url"])
    linhas.append("")
    return linhas


def compor_email(novos, alterados):
    partes = []
    if novos:
        partes.append("%d novo%s" % (len(novos), "s" if len(novos) > 1 else ""))
    if alterados:
        partes.append(
            "%d alteraç%s" % (len(alterados), "ões" if len(alterados) > 1 else "ão")
        )
    assunto = "%s em %s" % (" e ".join(partes), CONCELHO)

    linhas, blocos = [], []

    if novos:
        linhas += ["NOVOS", ""]
        blocos.append('<h3 style="margin:0 0 10px">Novos</h3>')
        for item in novos:
            linhas += _linhas_texto(item)
            blocos.append(_bloco_html(item))

    if alterados:
        linhas += ["ALTERAÇÕES", ""]
        blocos.append('<h3 style="margin:22px 0 10px">Alterações</h3>')
        for item, mudancas in alterados:
            linhas += _linhas_texto(item, mudancas)
            blocos.append(_bloco_html(item, mudancas))

    html = """<html><body style="font-family:-apple-system,Segoe UI,Arial,sans-serif">
      <h2 style="margin:0 0 4px">{assunto}</h2>
      <p style="color:#666;margin:0 0 18px">
        Fontes: Portal das Finanças, e-leiloes.pt, Leilosoc e Citius ·
        <a href="https://ori-coura.github.io/leiloes-coura-bot/">ver todos</a>
      </p>
      {blocos}
    </body></html>""".format(
        assunto=assunto, blocos="".join(blocos)
    )

    return assunto, "\n".join(linhas), html


# --- Principal --------------------------------------------------------------


def main():
    carregar_env()
    analisador = argparse.ArgumentParser(description=__doc__)
    analisador.add_argument(
        "--dry-run",
        action="store_true",
        help="mostra o que faria, sem enviar email nem gravar seen.json",
    )
    analisador.add_argument(
        "--init",
        action="store_true",
        help="marca tudo o que existe agora como visto, sem enviar email",
    )
    analisador.add_argument(
        "--testar-email",
        action="store_true",
        help="envia um email de teste e termina (para validar os secrets)",
    )
    analisador.add_argument(
        "--fonte",
        choices=[modulo.NOME for modulo in FONTES],
        help="correr só uma das fontes",
    )
    analisador.add_argument(
        "--url",
        help="testar o parser das Finanças contra a listagem de outro concelho",
    )
    argumentos = analisador.parse_args()

    if argumentos.testar_email:
        # Diagnóstico sem expor segredos: o GitHub mascara os valores no log,
        # mas o comprimento chega para distinguir "colado mal" de "conta errada".
        print(
            "EMAIL_USER com %d caracteres, EMAIL_PASS com %d (esperados 16), "
            "EMAIL_TO com %d."
            % (
                len((os.environ.get("EMAIL_USER") or "").strip()),
                len((os.environ.get("EMAIL_PASS") or "").replace(" ", "").strip()),
                len((os.environ.get("EMAIL_TO") or "").strip()),
            )
        )
        destino = enviar_email(
            "Teste do monitor de leilões de %s" % CONCELHO,
            "Se estás a ler isto, o envio por Gmail está a funcionar.\n\n"
            "A partir de agora só recebes email quando houver mesmo novidades ou\n"
            "alterações. A página com tudo está em\n"
            "https://ori-coura.github.io/leiloes-coura-bot/\n",
            '<html><body style="font-family:-apple-system,Segoe UI,Arial,sans-serif">'
            "<h2>Teste do monitor de leilões</h2>"
            "<p>Se estás a ler isto, o envio por Gmail está a funcionar.</p>"
            "<p>A partir de agora só recebes email quando houver mesmo novidades ou "
            "alterações. A página com tudo está em "
            '<a href="https://ori-coura.github.io/leiloes-coura-bot/">'
            "ori-coura.github.io/leiloes-coura-bot</a>.</p></body></html>",
        )
        print("Email de teste enviado para %s." % destino)
        return 0

    if argumentos.url:
        itens, total = fonte_financas.listar_todos(argumentos.url, validar_titulo=False)
        print("Total anunciado: %s | itens extraídos: %d" % (total, len(itens)))
        for item in itens:
            print(json.dumps(item, ensure_ascii=False, indent=2))
        return 0

    # O e-leiloes.pt filtra a porta 443 a IPs estrangeiros/datacenter, por isso é
    # inalcançável a partir do GitHub Actions (diagnosticado a 26/07/2026: DNS
    # resolve, TCP 443 não abre). O workflow salta-o com SALTAR_FONTES=eleiloes;
    # no Mac, com IP português, corre normalmente.
    saltar = {
        nome.strip()
        for nome in os.environ.get("SALTAR_FONTES", "").split(",")
        if nome.strip()
    }

    modulos = [
        modulo
        for modulo in FONTES
        if (argumentos.fonte is None or modulo.NOME == argumentos.fonte)
        and modulo.NOME not in saltar
    ]
    for nome in sorted(saltar):
        print("[%s] saltada (SALTAR_FONTES)" % nome)

    estado = ler_estado()
    novos, alterados = [], []
    agora = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # Primeiro recolhe-se tudo, só depois se processa. É preciso ter as fontes
    # todas em mão para apanhar o mesmo anúncio vindo por dois caminhos; fazê-lo
    # dentro do ciclo dependia da ordem das fontes e não apanhava nada.
    falhas, colheita = [], {}
    for modulo in modulos:
        try:
            colheita[modulo.NOME] = modulo.recolher()
        except Exception as erro:
            # Uma fonte em baixo não pode calar as outras: regista-se e segue-se.
            print(
                "[%s] FALHOU: %s: %s" % (modulo.ETIQUETA, type(erro).__name__, erro),
                file=sys.stderr,
            )
            registo = estado["fontes"][modulo.NOME]
            registo["falhas_seguidas"] = registo.get("falhas_seguidas", 0) + 1
            falhas.append((modulo.ETIQUETA, erro, registo["falhas_seguidas"]))
            continue
        estado["fontes"][modulo.NOME]["verificado_em"] = agora
        estado["fontes"][modulo.NOME]["falhas_seguidas"] = 0

    recolhido = {nome: {i["id"] for i in itens} for nome, itens in colheita.items()}

    for modulo in modulos:
        if modulo.NOME not in colheita:
            continue
        itens = colheita[modulo.NOME]

        # O agregador também publica anúncios do e-leiloes. Se a fonte direta
        # correu nesta passagem (só acontece no Mac), fica a dela, que é mais
        # rica, e descarta-se a cópia para não avisar duas vezes.
        repetidos = [
            item
            for item in itens
            if item.get("duplica_de")
            and item["duplica_de"]["id"]
            in recolhido.get(item["duplica_de"]["fonte"], ())
        ]
        if repetidos:
            ids_repetidos = {item["id"] for item in repetidos}
            itens = [item for item in itens if item["id"] not in ids_repetidos]
            print(
                "[%s] %d repetido(s) de %s descartado(s)."
                % (
                    modulo.ETIQUETA,
                    len(repetidos),
                    repetidos[0]["duplica_de"]["fonte"],
                )
            )
        vistos = estado["fontes"][modulo.NOME]["itens"]
        ativos_agora = set()

        for item in itens:
            ativos_agora.add(item["id"])
            registo = vistos.get(item["id"])
            if registo is None:
                novos.append(item)
                registo = {"visto_em": agora}
                vistos[item["id"]] = registo
            elif registo.get("item"):
                mudancas = comparar(registo["item"], item)
                if mudancas:
                    alterados.append((item, mudancas))
            # O item é reescrito a cada passagem: o lance atual muda todos os dias.
            registo["item"] = item
            registo["ultima_vez_ativo"] = agora
            registo["ativo"] = True

        # O que já cá estava e deixou de aparecer na fonte passa a arquivo.
        for identificador, registo in vistos.items():
            if identificador not in ativos_agora:
                registo["ativo"] = False

    if not novos and not alterados:
        print("Nada de novo.")
        if falhas:
            if not argumentos.dry_run:
                gravar_estado(estado)
            return avaliar_falhas(falhas)
        if not argumentos.dry_run:
            # Grava mesmo assim: o commit diário mantém o repositório "ativo" e
            # impede o GitHub de desativar o agendamento por 60 dias sem atividade.
            gravar_estado(estado)
        return 0

    for item in novos:
        print("  NOVO      [%s] %s | %s" % (item["fonte"], item["id"], item["titulo"][:60]))
    for item, mudancas in alterados:
        print("  ALTERADO  [%s] %s | %s" % (item["fonte"], item["id"], item["titulo"][:60]))
        for rotulo, antes, depois in mudancas:
            print("            %s: %s -> %s" % (rotulo, antes, depois))

    if argumentos.init:
        print("Modo --init: marcados como vistos, sem email.")
    elif argumentos.dry_run:
        assunto, texto, _ = compor_email(novos, alterados)
        print("\n--- email que seria enviado ---\n%s\n\n%s" % (assunto, texto))
        return 0
    else:
        assunto, texto, html = compor_email(novos, alterados)
        destino = enviar_email(assunto, texto, html)
        print("Email enviado para %s." % destino)

    gravar_estado(estado)
    return avaliar_falhas(falhas)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ScrapeError as erro:
        # Falha estrutural: a fonte mudou. Sai com erro para o GitHub Actions avisar.
        print("ERRO DE SCRAPING: %s" % erro, file=sys.stderr)
        sys.exit(2)
