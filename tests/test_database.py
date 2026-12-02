import unittest
from unittest.mock import MagicMock
from database import traduzir_sql, Connection, ssl_context
import ssl

class DatabaseTests(unittest.TestCase):
    def test_certificado_mantem_verificacao_e_hostname(self):
        context = ssl_context()
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
    def test_limite_e_parametros(self):
        self.assertEqual(traduzir_sql('SELECT FIRST 5 nome FROM produtos WHERE id_usuario = ?'), 'SELECT nome FROM produtos WHERE id_usuario = %s LIMIT 5')
    def test_parametros_nao_sao_interpolados(self):
        raw = MagicMock(); connection = Connection(raw)
        cursor = connection.cursor()
        value = "nome'; DROP TABLE usuario; --"
        cursor.execute('SELECT nome FROM usuario WHERE nome = ?', (value,))
        raw.cursor.return_value.execute.assert_called_with('SELECT nome FROM usuario WHERE nome = %s', (value,))
    def test_schema_reaplicado_apos_commit(self):
        raw = MagicMock(); connection = Connection(raw)
        connection.cursor().execute('SELECT 1'); connection.commit()
        self.assertFalse(connection.configured)
        connection.cursor().execute('SELECT 2')
        self.assertEqual([c.args[0] for c in raw.cursor.return_value.execute.call_args_list].count('SET LOCAL search_path TO precocerto, pg_catalog'), 2)
