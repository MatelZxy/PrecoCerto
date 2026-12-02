"""Valores decimais; regra legada: acréscimo e lucro sobre o custo."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

def decimal_value(value):
    text=str(value).strip().replace('R$','').replace(' ','')
    if len(text)>64:raise ValueError('Valor numérico muito longo.')
    if ',' in text:text=text.replace('.','').replace(',','.')
    try:result=Decimal(text)
    except InvalidOperation as exc:raise ValueError('Número inválido.') from exc
    if not result.is_finite() or abs(result)>Decimal('999999999999'):
        raise ValueError('Número fora do limite permitido.')
    return result

def dinheiro(value):return decimal_value(value).quantize(Decimal('.01'),rounding=ROUND_HALF_UP)

def precificar(custo,acrescimo,preco):
    custo=dinheiro(custo);acrescimo=decimal_value(acrescimo);preco=decimal_value(preco)
    if custo<0 or acrescimo<0 or preco<0:raise ValueError('Valores de precificação inválidos.')
    sugestao=dinheiro(custo*(1+acrescimo/100))
    lucro=dinheiro((preco-custo)/custo*100) if custo else Decimal('0.00')
    return custo,sugestao,lucro

def converter_quantidade(value, origem, destino):
    value=decimal_value(value)
    familias={1:'peso',2:'peso',3:'volume',4:'volume',5:'unidade'}
    if origem not in familias or destino not in familias or familias[origem]!=familias[destino]:
        raise ValueError('Unidades incompatíveis na receita.')
    fator={1:Decimal(1000),2:Decimal(1),3:Decimal(1000),4:Decimal(1),5:Decimal(1)}
    return value*fator[origem]/fator[destino]
def custo_insumo(custo, quantidade, unidade_compra, unidade_receita):
    return decimal_value(custo)*converter_quantidade(quantidade,unidade_receita,unidade_compra)


def recalcular_produtos(cursor, id_usuario):
    cursor.execute('SELECT mao_obra FROM usuario WHERE id_usuario = ?', (id_usuario,))
    usuario = cursor.fetchone()
    if not usuario:
        return
    mao_obra = decimal_value(usuario[0] or 0)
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
        custo,sugestao,lucro = precificar(totais.get(id_produto, 0) + mao_obra,acrescimo or 0,preco)
        cursor.execute('''UPDATE produtos SET custo_total = ?, sugestao = ?, lucro_unidade = ?, version = version + 1
            WHERE id_produto = ? AND id_usuario = ?''', (custo, sugestao, lucro, id_produto, id_usuario))
