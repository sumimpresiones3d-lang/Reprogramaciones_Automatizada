"""
Script simple para abrir el navegador con las cookies de Matias.
Útil para acceder rápido al formulario de reprogramación.
"""

import os
from playwright.sync_api import sync_playwright
from dotenv import load_dotenv

load_dotenv()

def load_cookies():
    """Carga las cookies de matias_cookies.txt"""
    if not os.path.exists("matias_cookies.txt"):
        print("❌ No se encontró matias_cookies.txt")
        return []
    
    try:
        cookies = []
        with open("matias_cookies.txt", "r") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                
                # Parse Netscape format: domain \t flag \t path \t secure \t expiration \t name \t value
                parts = line.split("\t")
                if len(parts) == 7:
                    domain, flag, path, secure, expiration, name, value = parts
                    cookies.append({
                        "name": name,
                        "value": value,
                        "domain": domain,
                        "path": path,
                        "expires": int(expiration) if expiration.isdigit() else -1,
                        "httpOnly": False,
                        "secure": secure == "TRUE"
                    })
        
        print(f"✅ Cookies cargadas: {len(cookies)}")
        return cookies
        
    except Exception as e:
        print(f"❌ Error cargando cookies: {e}")
        return []


def main():
    """Abre el navegador con las cookies de Matias"""
    print("""
╔══════════════════════════════════════════════════════════════╗
║        🌐 Abrir Navegador con Cookies de Matias             ║
╚══════════════════════════════════════════════════════════════╝
    """)
    
    # Cargar cookies
    cookies = load_cookies()
    
    if not cookies:
        print("\n⚠️  Sin cookies, abriendo navegador normal...")
    
    # URL del formulario
    url = "https://dbi.euroconnect.com.pe/dashboard/382"
    
    print(f"\n🚀 Abriendo navegador en: {url}")
    print("📌 El navegador quedará abierto para tu uso")
    print("🔒 Cierra esta ventana cuando termines\n")
    
    with sync_playwright() as p:
        # Abrir browser visible y maximizado
        browser = p.chromium.launch(
            headless=False, 
            args=["--start-maximized"]
        )
        
        context = browser.new_context(viewport={"width": 1920, "height": 1080})
        
        # Agregar cookies si existen
        if cookies:
            context.add_cookies(cookies)
            print("✅ Cookies aplicadas")
        
        page = context.new_page()
        
        try:
            page.goto(url, timeout=60000)
            print("✅ Página cargada\n")
            print("="*60)
            print("ℹ️  Puedes usar el navegador normalmente")
            print("ℹ️  Presiona Ctrl+C aquí para cerrar todo")
            print("="*60)
            
            # Mantener el navegador abierto hasta que el usuario lo cierre
            page.wait_for_timeout(999999999)  # Espera infinita (hasta Ctrl+C)
            
        except KeyboardInterrupt:
            print("\n\n👋 Cerrando navegador...")
        except Exception as e:
            print(f"\n❌ Error: {e}")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
