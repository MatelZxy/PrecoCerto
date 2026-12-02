"""Transactional recipe and stock operations. The caller owns commit/rollback."""
from decimal import Decimal
from custos import converter_quantidade, custo_insumo, decimal_value, dinheiro, recalcular_produtos

class NotFound(ValueError):pass
class StaleRecord(ValueError):pass

def version_check(actual,expected):
    if str(actual)!=str(expected):
        raise StaleRecord('Este registro mudou desde que o formulário foi aberto. Recarregue a página e confira os valores.')

def normalize_quantity(value,unit):
    amount=decimal_value(value)
    if amount<=0:raise ValueError('Informe uma quantidade maior que zero.')
    base={1:2,2:2,3:4,4:4,5:5}.get(unit)
    if base is None:raise ValueError('Unidade inválida.')
    amount=converter_quantidade(amount,unit,base)
    if base==5 and amount!=amount.to_integral_value():raise ValueError('Itens por unidade exigem quantidade inteira.')
    if amount!=amount.quantize(Decimal('.001')):raise ValueError('Use até três casas decimais em gramas ou mililitros.')
    return amount,base

def product(cursor,user,product_id):
    cursor.execute('SELECT id_produto,nome FROM produtos WHERE id_produto = ? AND id_usuario = ?', (product_id,user))
    row=cursor.fetchone()
    if not row:raise NotFound('Produto não encontrado.')
    return row

def change_recipe(cursor,user,product_id,ingredient_id,mode,quantity=None,unit=None,expected=None):
    product(cursor,user,product_id)
    cursor.execute('SELECT id_insumos,nome,unidade,custo_unitario,estoque FROM insumos WHERE id_insumos = ? AND id_usuario = ?', (ingredient_id,user))
    ingredient=cursor.fetchone()
    if not ingredient:raise NotFound('Insumo não encontrado.')
    cursor.execute('SELECT quantidade,unidade,version FROM insumos_utilizado WHERE id_produto = ? AND id_insumos = ?', (product_id,ingredient_id))
    previous=cursor.fetchone()
    if mode=='insert' and previous:raise ValueError('Este insumo já está na receita.')
    if mode!='insert' and not previous:raise NotFound('Insumo da receita não encontrado.')
    if mode=='update':version_check(previous[2],expected)
    old_stock=converter_quantidade(previous[0],previous[1],ingredient[2]) if previous else Decimal(0)
    if mode=='delete':new_quantity,new_unit,new_stock=Decimal(0),None,Decimal(0)
    else:
        new_quantity,new_unit=normalize_quantity(quantity,int(unit))
        new_stock=converter_quantidade(new_quantity,new_unit,ingredient[2])
    stock=decimal_value(ingredient[4])+old_stock-new_stock
    if stock<0:raise ValueError('Estoque insuficiente para essa quantidade.')
    cursor.execute('UPDATE insumos SET estoque = ?, version = version + 1 WHERE id_insumos = ? AND id_usuario = ?', (stock,ingredient_id,user))
    if mode=='insert':
        cursor.execute('INSERT INTO insumos_utilizado (quantidade,unidade,id_insumos,id_produto,id_usuario) VALUES (?,?,?,?,?)', (new_quantity,new_unit,ingredient_id,product_id,user))
    elif mode=='update':
        cursor.execute('UPDATE insumos_utilizado SET quantidade = ?, unidade = ?, version = version + 1 WHERE id_produto = ? AND id_insumos = ? AND id_usuario = ?', (new_quantity,new_unit,product_id,ingredient_id,user))
    else:
        cursor.execute('DELETE FROM insumos_utilizado WHERE id_produto = ? AND id_insumos = ? AND id_usuario = ?', (product_id,ingredient_id,user))
    recalcular_produtos(cursor,user)

def delete_product(cursor,user,product_id):
    product(cursor,user,product_id)
    cursor.execute('''SELECT i.id_insumos,i.unidade,iu.quantidade,iu.unidade FROM insumos_utilizado iu
        JOIN insumos i ON i.id_insumos=iu.id_insumos
        WHERE iu.id_produto = ? AND i.id_usuario = ? AND iu.id_usuario = ?''',(product_id,user,user))
    for ingredient,stock_unit,quantity,recipe_unit in cursor.fetchall():
        returned=converter_quantidade(quantity,recipe_unit,stock_unit)
        cursor.execute('UPDATE insumos SET estoque = estoque + ?, version = version + 1 WHERE id_insumos = ? AND id_usuario = ?', (returned,ingredient,user))
    cursor.execute('DELETE FROM insumos_utilizado WHERE id_produto = ? AND id_usuario = ?', (product_id,user))
    cursor.execute('DELETE FROM arquivos WHERE caminho = ? AND id_usuario = ?', ('uploads/produto'+str(product_id)+'.jpg',user))
    cursor.execute('DELETE FROM produtos WHERE id_produto = ? AND id_usuario = ?', (product_id,user))

def delete_ingredient(cursor,user,ingredient_id):
    cursor.execute('SELECT 1 FROM insumos WHERE id_insumos = ? AND id_usuario = ?', (ingredient_id,user))
    if not cursor.fetchone():raise NotFound('Insumo não encontrado.')
    cursor.execute('SELECT 1 FROM insumos_utilizado WHERE id_insumos = ? AND id_usuario = ?', (ingredient_id,user))
    if cursor.fetchone():raise ValueError('Este insumo está vinculado a um produto. Revise a receita antes de excluir.')
    cursor.execute('DELETE FROM insumos WHERE id_insumos = ? AND id_usuario = ?', (ingredient_id,user))
