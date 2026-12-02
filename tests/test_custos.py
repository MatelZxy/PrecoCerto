import unittest
from decimal import Decimal
from unittest.mock import MagicMock, patch
from datetime import datetime
from custos import custo_insumo, recalcular_produtos
from formatacao import numero_br, quantidade_br, data_hora_br

class CustosTests(unittest.TestCase):
    def test_conversao_de_unidades(self):
        self.assertEqual(custo_insumo(10.5,500,1,2),5.25)
        self.assertEqual(custo_insumo(.01,1,2,1),10)
        with self.assertRaises(ValueError): custo_insumo(10,1,1,3)
    def test_recalcula_produto_apos_mudar_insumo(self):
        cursor=MagicMock()
        cursor.fetchone.return_value=(20,)
        cursor.fetchall.side_effect=[[(1,40,40)],[(1,12,500,1,2)]]
        recalcular_produtos(cursor,7)
        self.assertEqual(cursor.execute.call_args.args[1],(26,Decimal('36.40'),Decimal('53.85'),1,7))
    def test_numeros_e_data(self):
        self.assertEqual(numero_br('1234.50'),'1.234,50')
        self.assertEqual(quantidade_br('1.500'),'1,5')
        with patch.dict('os.environ',{'PGHOST':'teste'}):
            self.assertEqual(data_hora_br(datetime(2026,12,2,2,12)),'01/12/2026 23:12')
