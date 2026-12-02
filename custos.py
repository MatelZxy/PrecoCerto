"""Atualização dos preços derivados quando um custo do usuário muda."""
def custo_insumo(custo, quantidade, unidade_compra, unidade_receita):
    custo, quantidade = float(custo), float(quantidade)
    if unidade_compra == unidade_receita:
        return custo * quantidade
    if (unidade_compra, unidade_receita) in ((1, 2), (3, 4)):
        return custo * quantidade / 1000
    if (unidade_compra, unidade_receita) in ((2, 1), (4, 3)):
        return custo * quantidade * 1000
    raise ValueError('Unidades incompatíveis na receita.')


def recalcular_produtos(cursor, id_usuario):
    cursor.execute('SELECT mao_obra FROM usuario WHERE id_usuario = ?', (id_usuario,))
    usuario = cursor.fetchone()
    if not usuario:
        return
    mao_obra = float(usuario[0] or 0)
    cursor.execute('SELECT id_produto, margem_lucro, preco FROM produtos WHERE id_usuario = ?', (id_usuario,))
    produtos = cursor.fetchall()
    cursor.execute('''SELECT iu.id_produto, i.custo_unitario, iu.quantidade, i.unidade, iu.unidade
        FROM insumos_utilizado iu JOIN insumos i ON i.id_insumos = iu.id_insumos
        JOIN produtos p ON p.id_produto = iu.id_produto
        WHERE p.id_usuario = ? AND i.id_usuario = ?''', (id_usuario, id_usuario))
    totais = {}
    for id_produto, custo, quantidade, compra, receita in cursor.fetchall():
        totais[id_produto] = totais.get(id_produto, 0) + custo_insumo(custo, quantidade, compra, receita)
    for id_produto, acrescimo, preco in produtos:
        custo = round(totais.get(id_produto, 0) + mao_obra, 2)
        sugestao = round(custo * (1 + float(acrescimo or 0) / 100), 2)
        lucro = round((float(preco) - custo) / custo * 100, 2) if custo else 0
        cursor.execute('''UPDATE produtos SET custo_total = ?, sugestao = ?, lucro_unidade = ?
            WHERE id_produto = ? AND id_usuario = ?''', (custo, sugestao, lucro, id_produto, id_usuario))
