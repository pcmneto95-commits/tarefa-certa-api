from tarefa_certa_api.services.local_analysis import analyze_locally


def test_separa_foco_e_pular_por_palavras_do_objetivo() -> None:
    result = analyze_locally(
        "Quero trabalhar em cibersegurança",
        "1. Redes de computadores\n2. Linux para segurança\n3. Teoria da arte\n"
        "4. História da moda",
    )

    assert "Redes de computadores" in result.focus_items
    assert "Linux para segurança" in result.focus_items
    assert set(result.skip_items) == {"Teoria da arte", "História da moda"}
    assert result.relevance_score == 50


def test_sem_ementa_sugere_etapas_da_area() -> None:
    result = analyze_locally("Quero aprender Python para back-end", "")

    assert "Sintaxe, variáveis e tipos" in result.focus_items
    assert result.relevance_score == 50
    assert result.skip_items == []


def test_sem_area_conhecida_usa_etapas_genericas() -> None:
    result = analyze_locally("Aprender a tocar violão", "")

    assert "Criar um mini-projeto" in result.focus_items


def test_nenhum_topico_relacionado_da_nota_zero() -> None:
    result = analyze_locally("Cibersegurança", "Culinária\nJardinagem\nBalé clássico")

    assert result.relevance_score == 0
    assert len(result.focus_items) == 3


def test_nota_sempre_entre_0_e_100_e_imagem_gera_aviso() -> None:
    result = analyze_locally(
        "Python", "Python\nPython avançado\nPython web", image_ignored=True
    )

    assert 0 <= result.relevance_score <= 100
    assert "imagem" in result.summary.lower()
