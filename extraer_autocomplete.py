import json
import os
from playwright.sync_api import sync_playwright

URL = "https://dbi.euroconnect.com.pe/dashboard/382"
COOKIES_FILE = "matias_cookies.txt"
OUTPUT_FILE = "modelos_autocomplete.json"


def load_netscape_cookies(path: str):
    cookies = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            parts = line.strip().split("\t")
            if len(parts) >= 7:
                cookie = {
                    "name": parts[5],
                    "value": parts[6],
                    "domain": parts[0],
                    "path": parts[2],
                    "secure": parts[3] == "TRUE",
                    "httpOnly": False,
                }
                if parts[4] != "0":
                    cookie["expires"] = int(parts[4])
                cookies.append(cookie)
    return cookies


def find_form_frame(page):
    for f in page.frames:
        url = (f.url or "").lower()
        if "jotform" in url:
            return f
    return None


def log_frames(page):
    print("Frames detectados:")
    for f in page.frames:
        print(f" - name={f.name} url={f.url}")


def find_frame_with_selector(page, selector: str):
    for f in page.frames:
        try:
            if f.query_selector(selector):
                return f
        except Exception:
            continue
    return None


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=False,
            channel="chrome",
            args=["--start-maximized"],
        )
        context = browser.new_context(viewport=None, no_viewport=True)

        if os.path.exists(COOKIES_FILE):
            cookies = load_netscape_cookies(COOKIES_FILE)
            if cookies:
                context.add_cookies(cookies)
                print(f"Cookies cargadas: {len(cookies)}")
            else:
                print("Advertencia: archivo de cookies vacio o sin formato valido.")
        else:
            print(f"Advertencia: no se encontro {COOKIES_FILE}")

        page = context.new_page()
        page.goto(URL, wait_until="domcontentloaded")
        page.wait_for_load_state("networkidle")

        frame = find_frame_with_selector(page, "#input_181")
        if not frame:
            try:
                page.wait_for_selector('iframe', timeout=12000)
            except Exception:
                pass
            frame = find_frame_with_selector(page, "#input_181") or find_form_frame(page)

        if not frame:
            print("No se encontro iframe jotform en el primer intento.")
            log_frames(page)
            print("Si la pagina pide login, inicia sesion en la ventana abierta y luego continua.")
            input("Presiona ENTER aqui cuando veas el formulario cargado: ")
            page.wait_for_timeout(1000)
            try:
                page.wait_for_selector("iframe", timeout=10000)
            except Exception:
                pass
            frame = find_frame_with_selector(page, "#input_181") or find_form_frame(page)
            if not frame:
                print("No se encontro iframe jotform despues del login/manual.")
                log_frames(page)
                browser.close()
                return

        if not frame:
            print("No se encontro iframe jotform")
            browser.close()
            return

        print(f"Usando frame: name={frame.name} url={frame.url}")

        try:
            frame.wait_for_selector("#input_181", timeout=8000)
        except Exception:
            print("No se encontro #input_181, listando algunos ids de inputs para debug:")
            try:
                ids = frame.eval_on_selector_all("input[id]", "els => els.map(e => e.id).slice(0,50)")
                print(ids)
            except Exception as e:
                print(f"No se pudieron listar inputs: {e}")
            browser.close()
            return

        # Intentar extraer directamente de la definicion de JotForm
        direct = frame.evaluate(
            """() => {
                const source = (window.JotForm && window.JotForm.autoCompletes && window.JotForm.autoCompletes['input_181']) || '';
                const options = source.split('|').map(s => s.trim()).filter(Boolean);
                return { source, options };
            }"""
        )

        if direct["options"]:
            options = sorted(set(direct["options"]))
            print("Opciones extraidas desde JotForm.autoCompletes:")
        else:
            options = []
            print("No se pudo leer JotForm.autoCompletes; probando por menu visual...")

            print("Haciendo clic en el campo y escribiendo para activar autocomplete...")
            frame.click("#input_181")
            frame.fill("#input_181", "")
            frame.type("#input_181", "w", delay=100)
            frame.wait_for_timeout(2000)

            print("Capturando HTML del frame para inspeccion...")
            frame_html = frame.evaluate("() => document.documentElement.outerHTML")
            with open("frame_debug.html", "w", encoding="utf-8") as f:
                f.write(frame_html)
            print("HTML guardado en frame_debug.html")

            result = frame.evaluate(
                """() => {
                    let menuItems = [];
                    let debugInfo = { foundElements: [], allUls: [], allDivs: [] };
                    document.querySelectorAll('ul').forEach((ul, idx) => {
                        const isVisible = ul.offsetParent !== null;
                        const classes = ul.className;
                        const id = ul.id;
                        debugInfo.allUls.push({idx, isVisible, classes, id, itemCount: ul.children.length});
                    });
                    document.querySelectorAll('div[style*="display"]').forEach((div, idx) => {
                        const isVisible = div.offsetParent !== null && !div.style.display.includes('none');
                        const classes = div.className;
                        const id = div.id;
                        if (isVisible && div.children.length > 0) {
                            debugInfo.allDivs.push({idx, classes, id, childCount: div.children.length});
                        }
                    });
                    const selectors = [
                        'ul[id*="autocomplete"] li',
                        'ul[style*="display: block"] li',
                        'ul[style*="display:block"] li',
                        '.ui-autocomplete.ui-menu .ui-menu-item',
                        '.ui-autocomplete .ui-menu-item',
                        'ul.ui-autocomplete li',
                        '[role="listbox"] [role="option"]',
                        '.ui-menu-item',
                        'li.ui-menu-item'
                    ];
                    for (const selector of selectors) {
                        const items = document.querySelectorAll(selector);
                        if (items.length > 0) {
                            debugInfo.foundElements.push({selector, count: items.length});
                            items.forEach(item => {
                                const text = item.textContent?.trim();
                                if (text) menuItems.push(text);
                            });
                            if (menuItems.length > 0) break;
                        }
                    }
                    return { options: [...new Set(menuItems)].sort(), debug: debugInfo };
                }"""
            )

            print(f"\nDEBUG - ULs encontrados: {len(result['debug']['allUls'])}")
            for ul in result["debug"]["allUls"]:
                print(f"  UL #{ul['idx']}: visible={ul['isVisible']}, classes='{ul['classes']}', id='{ul['id']}', items={ul['itemCount']}")

            print(f"\nDEBUG - DIVs visibles: {len(result['debug']['allDivs'])}")
            for div in result["debug"]["allDivs"][:10]:
                print(f"  DIV: classes='{div['classes']}', id='{div['id']}', children={div['childCount']}")

            print(f"\nDEBUG - Elementos encontrados con selectores:")
            for found in result["debug"]["foundElements"]:
                print(f"  {found['selector']}: {found['count']} items")

            options = result["options"]

        print(f"Total opciones: {len(options)}")
        for opt in options:
            print(opt)

        if options:
            with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
                json.dump(options, f, ensure_ascii=False, indent=2)
            print(f"Guardado en {OUTPUT_FILE}")

        browser.close()


if __name__ == "__main__":
    main()
