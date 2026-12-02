from decimal import Decimal, InvalidOperation
from datetime import timezone
from zoneinfo import ZoneInfo
import os


def numero_br(valor, casas=2):
    try:
        texto = format(Decimal(str(valor if valor is not None else 0)), ',.' + str(casas) + 'f')
        return texto.replace(',', '\x00').replace('.', ',').replace('\x00', '.')
    except (InvalidOperation, ValueError):
        return '—'


def quantidade_br(valor):
    return numero_br(valor, 3).rstrip('0').rstrip(',')


def data_hora_br(valor):
    if (os.environ.get('PGHOST') or os.environ.get('DATABASE_URL')) and valor.tzinfo is None:
        valor = valor.replace(tzinfo=timezone.utc)
    if valor.tzinfo is not None:
        valor = valor.astimezone(ZoneInfo(os.environ.get('APP_TIMEZONE', 'America/Sao_Paulo')))
    return valor.strftime('%d/%m/%Y %H:%M')
