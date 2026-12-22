from quietfail.terminal import printable


def test_printable_escapa_lo_que_mueve_el_cursor_o_cambia_el_orden():
    assert printable("a\x1b[2K\r\n\u202eb") == r"a\x1b[2K\r\n\u202eb"
    assert printable("Año ✓ 日本") == "Año ✓ 日本"
