"""
OCR local, seguro e limitado (JPG/PNG e PDF digitalizado) para o modo NVIDIA das demonstrações.

Princípios:
  • Nada de binário sai do servidor: o resultado é só TEXTO (o modelo NVIDIA só aceita texto).
  • O ficheiro é tratado num PROCESSO SEPARADO («worker», este mesmo ficheiro) com limites do sistema: memória (RLIMIT_AS),
    CPU (RLIMIT_CPU), tamanho de ficheiros criados (RLIMIT_FSIZE) e tempo total; ambiente mínimo (sem segredos); grupo de processos
    próprio, morto por inteiro ao exceder o tempo.
  • Validação por assinatura do ficheiro (não por extensão/MIME), tamanho máximo, pixéis máximos ANTES de decodificar (bombas de descompressão),
    PDFs cifrados recusados, nº MÁXIMO BAIXO de páginas (recusa em vez de truncar em silêncio).
  • Temporários: um diretório 0700 por pedido, sempre apagado (sucesso, erro ou tempo excedido).
  • Concorrência: no máximo 1 OCR de cada vez (proteção de memória em instâncias pequenas); os outros esperam pouco e recebem «ocupado».
Dependências: binário ``tesseract`` (+ dados ``por`` e ``eng``), ``pypdfium2`` (só PDFs) e Pillow. Sem serviços pagos nem rede.
"""
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
from functools import lru_cache
from typing import Any, Dict, Optional, Tuple

MAX_FILE_BYTES = 5 * 1024 * 1024         # (as demos já limitam a 1 MiB; este é o teto de segurança deste módulo)
MAX_PAGES = 3                            # PDFs digitalizados com mais páginas são recusados
MAX_IMAGE_PIXELS = 12_000_000            # ≈ 4000×3000 (lido do cabeçalho, antes de decodificar)
MAX_PAGE_POINTS = 2000                   # lado máximo de uma página PDF em pontos (≈ 70 cm)
TARGET_DPI = 200
MAX_SIDE_PX = 2400                       # lado máximo da imagem enviada ao tesseract (reduz-se se maior)
MAX_TEXT_CHARS = 60_000
MIN_TEXT_CHARS = 40
MEM_LIMIT_BYTES = 1536 * 1024 * 1024
CPU_LIMIT_S = 60
TESSERACT_TIMEOUT_S = 25                 # por página
TOTAL_TIMEOUT_S = 70                     # processo inteiro (rasterização + OCR de ≤3 páginas)
QUEUE_WAIT_S = 8
TMP_ROOT: Optional[str] = None           # diretório pai dos temporários (None ⇒ temp do sistema); injetável em testes

_slot = threading.BoundedSemaphore(1)


class OcrError(RuntimeError):
    """Erro seguro para mostrar ao utilizador (frases fixas, sem caminhos nem conteúdo do ficheiro)."""


# ───────────────────────────────────────────────────────────── disponibilidade
@lru_cache(maxsize=1)
def _langs() -> Tuple[str, ...]:
    exe = shutil.which("tesseract")
    if not exe:
        return ()
    try:
        out = subprocess.run([exe, "--list-langs"], capture_output=True, timeout=10, check=False, env=_clean_env())
    except Exception:
        return ()
    names = [ln.strip() for ln in out.stdout.decode("utf-8", "replace").splitlines()[1:]]
    return tuple(n for n in names if n in ("por", "eng"))


def _tesseract_lang() -> str:
    langs = _langs()
    if "por" in langs and "eng" in langs:
        return "por+eng"
    if langs:
        return langs[0]
    return ""


def available() -> Dict[str, bool]:
    """Capacidades deste servidor (sem segredos): imagens precisam de tesseract+Pillow; PDF digitalizado também de pypdfium2."""
    has_tess = bool(shutil.which("tesseract")) and bool(_tesseract_lang())
    try:
        import PIL  # noqa: F401
        has_pil = True
    except ImportError:
        has_pil = False
    try:
        import pypdfium2  # noqa: F401
        has_pdfium = True
    except ImportError:
        has_pdfium = False
    return {"images": has_tess and has_pil, "scanned_pdf": has_tess and has_pil and has_pdfium}


def _clean_env() -> Dict[str, str]:
    """Ambiente MÍNIMO para os subprocessos: nenhum segredo (NVIDIA_API_KEY, Mongo, JWT, …) é herdado."""
    env = {"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"), "LANG": "C.UTF-8", "OMP_THREAD_LIMIT": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    if os.environ.get("TESSDATA_PREFIX"):
        env["TESSDATA_PREFIX"] = os.environ["TESSDATA_PREFIX"]
    return env


# ───────────────────────────────────────────────────────────── API (processo principal)
def ocr_file(path: str, mime_type: Optional[str] = None) -> Tuple[str, str]:
    """(texto, origem) com origem ∈ {ocr_image, ocr_pdf}. Bloqueante (chamar numa thread). Falha fechada com OcrError."""
    try:
        size = os.path.getsize(path)
    except OSError:
        raise OcrError("Não foi possível ler o ficheiro.") from None
    if size <= 0:
        raise OcrError("O ficheiro está vazio.")
    if size > MAX_FILE_BYTES:
        raise OcrError(f"Ficheiro demasiado grande para OCR (máx. {MAX_FILE_BYTES // (1024 * 1024)} MB).")
    kind = _sniff(path)
    if kind is None:
        raise OcrError("Formato não suportado para OCR: só JPG, PNG ou PDF.")
    caps = available()
    if kind == "pdf" and not caps["scanned_pdf"]:
        raise OcrError("O OCR de PDF digitalizado não está instalado neste servidor.")
    if kind != "pdf" and not caps["images"]:
        raise OcrError("O OCR de imagens não está instalado neste servidor.")
    if not _slot.acquire(timeout=QUEUE_WAIT_S):
        raise OcrError("O OCR está ocupado com outro documento; tente novamente dentro de instantes.")
    work = None
    try:
        work = tempfile.mkdtemp(prefix="domos-ocr-", dir=TMP_ROOT)          # 0700 por omissão
        os.chmod(work, 0o700)
        res = _run_worker(kind, path, work)
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        _slot.release()
    if not res.get("ok"):
        raise OcrError(str(res.get("message") or "O OCR falhou."))
    text = str(res.get("text") or "").strip()
    if len(text) < MIN_TEXT_CHARS:
        raise OcrError("Não foi possível obter texto legível do documento por OCR (imagem desfocada, muito pequena ou sem texto).")
    return text[:MAX_TEXT_CHARS], ("ocr_pdf" if kind == "pdf" else "ocr_image")


def _sniff(path: str) -> Optional[str]:
    try:
        with open(path, "rb") as f:
            head = f.read(16)
    except OSError:
        return None
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if head[:3] == b"\xff\xd8\xff":
        return "jpeg"
    return None


def _limits():
    resource.setrlimit(resource.RLIMIT_AS, (MEM_LIMIT_BYTES, MEM_LIMIT_BYTES))
    resource.setrlimit(resource.RLIMIT_CPU, (CPU_LIMIT_S, CPU_LIMIT_S))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 * 1024 * 1024, 64 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    os.setsid()                                                               # grupo próprio: o tempo excedido mata tudo


def _run_worker(kind: str, path: str, work: str) -> Dict[str, Any]:
    cmd = [sys.executable, "-I", os.path.abspath(__file__), "--worker", kind, path, work, _tesseract_lang()]
    env = _clean_env()
    env["TMPDIR"] = work
    try:
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env, preexec_fn=_limits, cwd=work)
    except Exception:
        raise OcrError("Não foi possível iniciar o OCR local.") from None
    try:
        out, _ = proc.communicate(timeout=TOTAL_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        raise OcrError("O OCR excedeu o tempo limite (documento demasiado complexo).") from None
    finally:
        _kill_group(proc)                                                     # sem processos órfãos (tesseract) em qualquer caminho
    if len(out or b"") > 1_000_000:
        raise OcrError("O OCR devolveu uma resposta inesperada.")
    try:
        data = json.loads((out or b"").decode("utf-8", "replace").strip().splitlines()[-1])
        if not isinstance(data, dict):
            raise ValueError
        return data
    except Exception:
        if proc.returncode in (-signal.SIGKILL, -signal.SIGXCPU, -signal.SIGSEGV, -signal.SIGABRT, 1, 137):
            raise OcrError("O OCR foi interrompido por exceder os limites de memória ou tempo (documento demasiado pesado).") from None
        raise OcrError("O OCR falhou ao processar o documento.") from None


def _kill_group(proc: "subprocess.Popen") -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        pass
    try:
        proc.wait(timeout=5)
    except Exception:
        pass


# ───────────────────────────────────────────────────────────── worker (processo separado)
def _fail(msg: str, code: str = "error") -> None:
    sys.stdout.write(json.dumps({"ok": False, "code": code, "message": msg}, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    sys.exit(0)


def _tesseract(png_path: str, lang: str) -> str:
    exe = shutil.which("tesseract")
    if not exe or not lang:
        _fail("O OCR não está instalado neste servidor.", "unavailable")
    try:
        r = subprocess.run([exe, png_path, "stdout", "-l", lang, "--dpi", str(TARGET_DPI)], capture_output=True, timeout=TESSERACT_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        _fail("O OCR excedeu o tempo limite numa página.", "timeout")
    if r.returncode != 0:
        _fail("O OCR falhou ao ler a imagem.", "ocr_failed")
    return r.stdout.decode("utf-8", "replace")


def _prepare_image(img, work: str, name: str) -> str:
    """Imagem → PNG RGB em tons seguros, orientada e reduzida (lado ≤ MAX_SIDE_PX); devolve o caminho."""
    from PIL import ImageOps
    img = ImageOps.exif_transpose(img)
    if img.mode not in ("RGB", "L"):
        bg = img.convert("RGBA")
        from PIL import Image
        canvas = Image.new("RGB", bg.size, (255, 255, 255))
        canvas.paste(bg, mask=bg.split()[-1])
        img = canvas
    w, h = img.size
    longest = max(w, h)
    if longest > MAX_SIDE_PX:
        s = MAX_SIDE_PX / float(longest)
        from PIL import Image
        img = img.resize((max(1, int(w * s)), max(1, int(h * s))), Image.LANCZOS)
    out = os.path.join(work, name)
    img.save(out, format="PNG")
    return out


def _worker_image(path: str, work: str, lang: str) -> str:
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None                        # o cabeçalho é lido sem decodificar; o limite é verificado abaixo, com mensagem clara
    try:
        with Image.open(path) as probe:
            if probe.format not in ("PNG", "JPEG"):
                _fail("Formato de imagem não suportado: só JPG ou PNG.", "format")
            w, h = probe.size
            if w * h > MAX_IMAGE_PIXELS or w < 1 or h < 1:
                _fail(f"Imagem demasiado grande (máx. {MAX_IMAGE_PIXELS // 1_000_000} megapixéis).", "too_large")
            if getattr(probe, "n_frames", 1) > 1:
                _fail("Imagens com várias frames não são suportadas.", "format")
            probe.load()
            png = _prepare_image(probe, work, "page-1.png")
    except SystemExit:
        raise
    except Exception:
        _fail("Imagem inválida ou corrompida.", "corrupt")
    return _tesseract(png, lang)


def _worker_pdf(path: str, work: str, lang: str) -> str:
    try:
        import pypdfium2 as pdfium
    except ImportError:
        _fail("O OCR de PDF digitalizado não está instalado neste servidor.", "unavailable")
    try:
        doc = pdfium.PdfDocument(path)
    except Exception as e:
        msg = str(e).lower()
        if "password" in msg:
            _fail("PDF protegido por palavra-passe: não é possível fazer OCR.", "encrypted")
        _fail("PDF inválido ou corrompido.", "corrupt")
    try:
        n = len(doc)
        if n < 1:
            _fail("PDF sem páginas.", "corrupt")
        if n > MAX_PAGES:
            _fail(f"PDF digitalizado com {n} páginas: o máximo para OCR é {MAX_PAGES}. Divida o documento.", "too_many_pages")
        parts = []
        for i in range(n):
            page = doc[i]
            wpt, hpt = page.get_size()
            if wpt <= 0 or hpt <= 0 or max(wpt, hpt) > MAX_PAGE_POINTS:
                _fail("Página de PDF com dimensões inválidas ou excessivas.", "too_large")
            scale = TARGET_DPI / 72.0
            if max(wpt, hpt) * scale > MAX_SIDE_PX:
                scale = MAX_SIDE_PX / max(wpt, hpt)
            if int(wpt * scale) * int(hpt * scale) > MAX_IMAGE_PIXELS:
                _fail("Página de PDF demasiado grande para OCR.", "too_large")
            bitmap = page.render(scale=scale)
            pil = bitmap.to_pil()
            png = _prepare_image(pil, work, f"page-{i + 1}.png")
            parts.append(_tesseract(png, lang))
            try:
                os.unlink(png)
            except OSError:
                pass
        return "\n\n".join(p.strip() for p in parts if p.strip())
    finally:
        try:
            doc.close()
        except Exception:
            pass


def _worker_main(argv) -> None:
    kind, path, work, lang = argv[0], argv[1], argv[2], argv[3] if len(argv) > 3 else ""
    try:
        text = _worker_pdf(path, work, lang) if kind == "pdf" else _worker_image(path, work, lang)
    except MemoryError:
        _fail("O documento excede o limite de memória do OCR.", "memory")
    sys.stdout.write(json.dumps({"ok": True, "text": text[:MAX_TEXT_CHARS]}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    if len(sys.argv) >= 5 and sys.argv[1] == "--worker":
        _worker_main(sys.argv[2:])
    else:
        sys.exit(2)
