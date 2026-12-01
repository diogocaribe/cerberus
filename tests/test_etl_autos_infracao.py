import pytest

from cerberus.etl_autos_infracao import _clean, fix_coordinate


@pytest.mark.parametrize(
    "lat, lon, expected",
    [
        (-12.2446, -37.8569, (-12.2446, -37.8569, "original")),
        (-1063704.0, -4083355.0, (-10.63704, -40.83355, "corrigida")),   # perdeu o decimal
        (-13076640.0, -38161696.0, (-13.07664, -38.161696, "corrigida")),
        (-12.28715991973877, -3897405.0, (-12.2871599, -38.97405, "corrigida")),
        (9.40075969696045, 38.22043991088867, (-9.4007597, -38.2204399, "corrigida")),  # sinal
        (-12.98859977722168, 43.992698669433594, (-12.9885998, -43.9926987, "corrigida")),
        (-39.5, -12.5, (-12.5, -39.5, "corrigida")),                       # lat/long invertidas
        (-24.512739181518555, -84.9568862915039, (None, None, "invalida")),
        (-12.939499855041504, -12.939499855041504, (None, None, "invalida")),
        (0.0, 0.0, (None, None, "invalida")),
        (None, -38.0, (None, None, "invalida")),
    ],
)
def test_fix_coordinate(lat, lon, expected):
    got = fix_coordinate(lat, lon)
    assert got[2] == expected[2]
    if expected[0] is None:
        assert got[:2] == (None, None)
    else:
        assert got[0] == pytest.approx(expected[0], abs=1e-6)
        assert got[1] == pytest.approx(expected[1], abs=1e-6)


def test_clean():
    assert _clean("  abc\x00  ") == "abc"
    assert _clean("   ") is None
    assert _clean(5) == 5


def test_transform_clientes():
    from cerberus.etl_autos_infracao import transform_clientes

    clientes = [
        dict(cliente_id='0000000196', cliente='CRA', cpf=None, cnpj='04765940000122',
             rg=None, denunciante=None, excluido=0),
        dict(cliente_id='0000000200 ', cliente=' FULANO ', cpf='02688112538 ', cnpj='',
             rg=None, denunciante=0, excluido=None),
    ]
    vinculos = [
        dict(processo_id='P1', cliente_id='0000000196', gerador_acao=1),
        dict(processo_id='P1', cliente_id='0000000200', gerador_acao=0),
        dict(processo_id='P1', cliente_id='0000000200', gerador_acao=0),  # repetido
        dict(processo_id='P2', cliente_id='0000000200', gerador_acao=0),  # auto fora
        dict(processo_id='P1', cliente_id='9999999999', gerador_acao=0),  # sem cliente
    ]
    cliente_rows, vinculo_rows = transform_clientes(clientes, vinculos, {'P1'})

    assert cliente_rows == [
        ('0000000196', 'CRA', None, '04765940000122', None, None, False),
        ('0000000200', 'FULANO', '02688112538', None, None, '0', None),
    ]
    assert sorted(vinculo_rows) == [
        ('P1', '0000000196', True),
        ('P1', '0000000200', False),
    ]
