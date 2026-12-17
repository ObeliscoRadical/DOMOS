"""
OCR local seguro e limitado (ocr_local.py): imagens JPG/PNG e PDF digitalizado → texto. Só dados fictícios, sem rede, sem fornecedor.
Executar:  cd backend && python -m pytest tests/test_ocr_local.py -q
Os testes de leitura precisam de `tesseract` (+por/eng) e `pypdfium2`; os de recusa correm em qualquer ambiente.
"""
import io
import os
import struct
import subprocess
import time
import zlib

import pytest
from PIL import Image, ImageDraw, ImageFont

import ocr_local

HAS = ocr_local.available()
needs_ocr = pytest.mark.skipif(not HAS["scanned_pdf"], reason="tesseract/pypdfium2 não instalados")
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
LINES = ["Fatura FT 2026/001  Fornecedor Ficticio Lda  NIF 500000000", "Descrição: Instalação de cabo 3x2.5 (20 m)", "Total 160,00 EUR   IVA 23%"]


def _img(w=1100, h=300, lines=LINES, size=28):
    img = Image.new("RGB", (w, h), "white"); d = ImageDraw.Draw(img)
    f = ImageFont.truetype(FONT, size)
    for i, t in enumerate(lines):
        d.text((30, 40 + 60 * i), t, font=f, fill="black")
    return img


def _bytes(img, fmt, **kw):
    b = io.BytesIO(); img.save(b, format=fmt, **kw); return b.getvalue()


@pytest.fixture(autouse=True)
def tmp_root(tmp_path, monkeypatch):
    """Todos os temporários do OCR vão para uma pasta própria, para provar a limpeza."""
    root = tmp_path / "ocr-tmp"; root.mkdir()
    monkeypatch.setattr(ocr_local, "TMP_ROOT", str(root))
    return root


def _file(tmp_path, name, data):
    p = tmp_path / name; p.write_bytes(data); return str(p)


def _leftovers(root):
    return list(os.listdir(root))


# ── leitura ───────────────────────────────────────────────────────────────────
@needs_ocr
@pytest.mark.parametrize("fmt,name,kw", [("PNG", "f.png", {}), ("JPEG", "f.jpg", {"quality": 85})])
def test_images_are_read_with_portuguese_accents(tmp_path, tmp_root, fmt, name, kw):
    text, origin = ocr_local.ocr_file(_file(tmp_path, name, _bytes(_img(), fmt, **kw)), None)
    assert origin == "ocr_image" and "Fornecedor" in text and "160,00" in text and "Instalação" in text
    assert _leftovers(tmp_root) == []                                                    # temporários apagados


@needs_ocr
def test_scanned_pdf_up_to_the_page_limit_is_read(tmp_path, tmp_root):
    pages = [_img(lines=[f"Página {i + 1} Fornecedor Ficticio Lda total {i + 1}60,00 EUR IVA 23%"]) for i in range(ocr_local.MAX_PAGES)]
    b = io.BytesIO(); pages[0].save(b, format="PDF", save_all=True, append_images=pages[1:])
    text, origin = ocr_local.ocr_file(_file(tmp_path, "s.pdf", b.getvalue()), "application/pdf")
    assert origin == "ocr_pdf" and "Página 1" in text and f"Página {ocr_local.MAX_PAGES}" in text
    assert _leftovers(tmp_root) == []


@needs_ocr
def test_large_photo_is_downscaled_and_exif_rotation_applied(tmp_path, tmp_root):
    big = _img(w=3000, h=900, lines=LINES, size=60)                                      # 2,7 MP: dentro do limite, acima do lado máximo
    exif = Image.Exif(); exif[274] = 1
    text, _ = ocr_local.ocr_file(_file(tmp_path, "big.jpg", _bytes(big, "JPEG", quality=85, exif=exif)), "image/jpeg")
    assert "160,00" in text and _leftovers(tmp_root) == []


# ── recusas claras (não precisam de OCR instalado para validar a lógica de ficheiro) ─
def test_extension_and_mime_are_not_trusted_only_the_signature(tmp_path, tmp_root):
    with pytest.raises(ocr_local.OcrError, match="Formato não suportado"):
        ocr_local.ocr_file(_file(tmp_path, "falso.png", b"MZ\x90\x00" + b"0" * 200), "image/png")
    with pytest.raises(ocr_local.OcrError, match="Formato não suportado"):
        ocr_local.ocr_file(_file(tmp_path, "texto.pdf", b"isto nao e um pdf" * 20), "application/pdf")
    with pytest.raises(ocr_local.OcrError, match="vazio"):
        ocr_local.ocr_file(_file(tmp_path, "vazio.png", b""), None)
    assert _leftovers(tmp_root) == []


def test_oversized_file_is_refused_before_any_processing(tmp_path, tmp_root, monkeypatch):
    monkeypatch.setattr(ocr_local, "MAX_FILE_BYTES", 2048)
    called = []
    monkeypatch.setattr(ocr_local, "_run_worker", lambda *a, **k: called.append(1))
    with pytest.raises(ocr_local.OcrError, match="demasiado grande"):
        ocr_local.ocr_file(_file(tmp_path, "g.png", _bytes(_img(), "PNG")), None)
    assert not called and _leftovers(tmp_root) == []


@needs_ocr
def test_decompression_bomb_is_refused_from_the_header_without_decoding(tmp_path, tmp_root):
    # PNG 6000×6000 (36 MP) quase todo branco: poucos KB em disco, enorme em memória
    raw = _bytes(Image.new("L", (6000, 6000), 255), "PNG", optimize=True)
    assert len(raw) < 200_000
    t0 = time.time()
    with pytest.raises(ocr_local.OcrError, match="demasiado grande"):
        ocr_local.ocr_file(_file(tmp_path, "bomba.png", raw), None)
    assert time.time() - t0 < 10 and _leftovers(tmp_root) == []


@needs_ocr
def test_pdf_with_too_many_pages_is_refused_not_truncated(tmp_path, tmp_root):
    pages = [_img() for _ in range(ocr_local.MAX_PAGES + 1)]
    b = io.BytesIO(); pages[0].save(b, format="PDF", save_all=True, append_images=pages[1:])
    with pytest.raises(ocr_local.OcrError, match=f"máximo para OCR é {ocr_local.MAX_PAGES}"):
        ocr_local.ocr_file(_file(tmp_path, "longo.pdf", b.getvalue()), None)
    assert _leftovers(tmp_root) == []


@needs_ocr
def test_pdf_page_with_excessive_dimensions_is_refused(tmp_path, tmp_root):
    from reportlab.pdfgen import canvas
    b = io.BytesIO(); c = canvas.Canvas(b, pagesize=(5000, 5000)); c.drawString(100, 100, "x"); c.save()
    with pytest.raises(ocr_local.OcrError, match="dimensões|demasiado grande"):
        ocr_local.ocr_file(_file(tmp_path, "gigante.pdf", b.getvalue()), None)
    assert _leftovers(tmp_root) == []


@needs_ocr
def test_encrypted_and_corrupt_pdfs_are_refused_clearly(tmp_path, tmp_root):
    from pypdf import PdfReader, PdfWriter
    src = io.BytesIO(); _img().save(src, format="PDF")
    w = PdfWriter(); [w.add_page(p) for p in PdfReader(io.BytesIO(src.getvalue())).pages]; w.encrypt("segredo-ficticio")
    enc = io.BytesIO(); w.write(enc)
    with pytest.raises(ocr_local.OcrError, match="palavra-passe"):
        ocr_local.ocr_file(_file(tmp_path, "cifrado.pdf", enc.getvalue()), None)
    with pytest.raises(ocr_local.OcrError, match="inválido ou corrompido|falhou"):
        ocr_local.ocr_file(_file(tmp_path, "lixo.pdf", b"%PDF-1.7\n" + os.urandom(2000)), None)
    with pytest.raises(ocr_local.OcrError, match="inválida ou corrompida"):
        ocr_local.ocr_file(_file(tmp_path, "lixo.png", b"\x89PNG\r\n\x1a\n" + os.urandom(2000)), None)
    assert _leftovers(tmp_root) == []


@needs_ocr
def test_blank_image_gives_a_clear_no_text_message(tmp_path, tmp_root):
    with pytest.raises(ocr_local.OcrError, match="texto legível"):
        ocr_local.ocr_file(_file(tmp_path, "branco.png", _bytes(Image.new("RGB", (800, 600), "white"), "PNG")), None)
    assert _leftovers(tmp_root) == []


# ── tempo, memória, processos e temporários ───────────────────────────────────
@needs_ocr
def test_timeout_kills_the_whole_process_group_and_cleans_up(tmp_path, tmp_root, monkeypatch):
    monkeypatch.setattr(ocr_local, "TOTAL_TIMEOUT_S", 0.05)
    t0 = time.time()
    with pytest.raises(ocr_local.OcrError, match="tempo limite"):
        ocr_local.ocr_file(_file(tmp_path, "f.png", _bytes(_img(), "PNG")), None)
    assert time.time() - t0 < 15 and _leftovers(tmp_root) == []
    out = subprocess.run(["pgrep", "-f", str(tmp_root)], capture_output=True)      # só os deste teste (a pasta temporária é argumento do worker)
    assert out.stdout.strip() == b""                                                      # nenhum worker/tesseract órfão


@needs_ocr
def test_memory_limit_is_enforced_by_the_worker_and_reported_clearly(tmp_path, tmp_root, monkeypatch):
    monkeypatch.setattr(ocr_local, "MEM_LIMIT_BYTES", 48 * 1024 * 1024)                   # impossível arrancar Pillow/pypdfium2 com isto
    with pytest.raises(ocr_local.OcrError, match="limites de memória|falhou"):
        ocr_local.ocr_file(_file(tmp_path, "f.png", _bytes(_img(), "PNG")), None)
    assert _leftovers(tmp_root) == []


@needs_ocr
def test_worker_environment_has_no_secrets(monkeypatch):
    for k in ("NVIDIA_API_KEY", "JWT_SECRET", "MONGO_URL", "EMERGENT_LLM_KEY"):
        monkeypatch.setenv(k, "segredo-ficticio-nao-deve-passar")
    env = ocr_local._clean_env()
    assert set(env) <= {"PATH", "LANG", "OMP_THREAD_LIMIT", "PYTHONDONTWRITEBYTECODE", "TESSDATA_PREFIX"}
    assert "segredo" not in "".join(env.values())


@needs_ocr
def test_only_one_ocr_at_a_time_and_busy_message(tmp_path, tmp_root, monkeypatch):
    monkeypatch.setattr(ocr_local, "QUEUE_WAIT_S", 0.05)
    assert ocr_local._slot.acquire(timeout=1)
    try:
        with pytest.raises(ocr_local.OcrError, match="ocupado"):
            ocr_local.ocr_file(_file(tmp_path, "f.png", _bytes(_img(), "PNG")), None)
    finally:
        ocr_local._slot.release()
    assert _leftovers(tmp_root) == []


def test_missing_binaries_give_clear_messages(tmp_path, tmp_root, monkeypatch):
    monkeypatch.setattr(ocr_local, "available", lambda: {"images": False, "scanned_pdf": False})
    with pytest.raises(ocr_local.OcrError, match="OCR de imagens não está instalado"):
        ocr_local.ocr_file(_file(tmp_path, "f.png", _bytes(_img(), "PNG")), None)
    b = io.BytesIO(); _img().save(b, format="PDF")
    with pytest.raises(ocr_local.OcrError, match="OCR de PDF digitalizado não está instalado"):
        ocr_local.ocr_file(_file(tmp_path, "f.pdf", b.getvalue()), None)
    assert _leftovers(tmp_root) == []


def test_errors_never_leak_paths_or_content(tmp_path, tmp_root):
    p = _file(tmp_path, "segredo-nome-do-cliente.png", b"\x89PNG\r\n\x1a\n" + os.urandom(500))
    if not HAS["images"]:
        pytest.skip("sem OCR")
    with pytest.raises(ocr_local.OcrError) as e:
        ocr_local.ocr_file(p, None)
    assert "segredo-nome" not in str(e.value) and str(tmp_path) not in str(e.value)
