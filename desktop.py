"""Portable Windows launcher. No console, credentials or external Python needed."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import webbrowser

import server
from runtime_paths import RESOURCE_ROOT, data_directory


def local_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def existing_instance(port):
    try:
        with local_opener().open(f'http://127.0.0.1:{port}/api/status', timeout=0.3) as response:
            status = json.loads(response.read(16384))
        return isinstance(status, dict) and status.get('app_id') == server.APP_ID and status.get('version') == server.VERSION
    except (OSError, ValueError):
        return False


class Service:
    def __init__(self, first_port=None):
        self.http = None
        self.thread = None
        first_port = server.CONFIG['port'] if first_port is None else first_port
        candidates = [0] if first_port == 0 else range(first_port, first_port + 10)
        for port in candidates:
            if port and existing_instance(port):
                self.port = port
                return
        for port in candidates:
            try:
                self.http = server.make_server(port)
            except OSError:
                continue
            self.port = self.http.server_port
            self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
            self.thread.start()
            return
        raise RuntimeError('No hay un puerto local disponible para abrir Puente. Cierra otras instancias e inténtalo otra vez.')

    @property
    def url(self):
        return f'http://127.0.0.1:{self.port}/'

    def close(self):
        if self.http:
            self.http.shutdown()
            self.http.server_close()
            self.thread.join(timeout=2)
            self.http = None
            server.CLIENT.key, server.CLIENT.verified = '', False


def open_interface(url):
    # Chromium supports Windows system-audio sharing; use its app window when present.
    candidates = []
    for variable in ('PROGRAMFILES', 'PROGRAMFILES(X86)', 'LOCALAPPDATA'):
        folder = os.environ.get(variable)
        if folder:
            candidates.extend(Path(folder) / relative for relative in (
                'Google/Chrome/Application/chrome.exe', 'Microsoft/Edge/Application/msedge.exe'))
    for executable in candidates:
        if executable.is_file():
            try:
                subprocess.Popen([str(executable), f'--app={url}'],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return
            except OSError:
                continue
    webbrowser.open(url)


def window(service, auto_open=True):
    import tkinter as tk
    from tkinter import messagebox

    root = tk.Tk()
    root.title(f'Puente Local {server.VERSION} · Ruso e inglés → español')
    root.geometry('440x325')
    root.resizable(False, False)
    root.configure(bg='#f6f3eb')
    icon = RESOURCE_ROOT / 'assets' / 'puente.ico'
    if icon.exists():
        root.iconbitmap(default=str(icon))
    tk.Label(root, text='puente.', font=('Segoe UI', 32, 'bold'), bg='#f6f3eb', fg='#143f36').pack(pady=(22, 0))
    tk.Label(root, text='Ruso e inglés → español', font=('Segoe UI', 11), bg='#f6f3eb', fg='#53645d').pack(pady=(0, 15))
    tk.Label(root, text='La aplicación está lista', font=('Segoe UI', 12, 'bold'), bg='#f6f3eb', fg='#143f36').pack()
    tk.Label(root, text=service.url, font=('Segoe UI', 10), bg='#f6f3eb', fg='#53645d').pack(pady=(3, 14))
    tk.Button(root, text='Abrir Puente', command=lambda: open_interface(service.url),
              font=('Segoe UI', 11, 'bold'), bg='#185648', fg='white', activebackground='#246c5c',
              activeforeground='white', relief='flat', padx=28, pady=7, cursor='hand2').pack()
    note = 'Mantén esta ventana abierta durante la clase.\nExporta la sesión antes de cerrar la aplicación.' if service.http else 'Puente ya estaba abierto en este equipo.\nEsta ventana no controla la sesión anterior.'
    tk.Label(root, text=note, font=('Segoe UI', 9), bg='#f6f3eb', fg='#53645d').pack(pady=(12, 5))

    def close():
        if service.http and not messagebox.askokcancel('Cerrar Puente',
                'Se detendrá la traducción y se olvidará la clave.\nExporta tu sesión en la interfaz antes de continuar.', parent=root):
            return
        root.destroy()

    tk.Button(root, text='Cerrar aplicación' if service.http else 'Cerrar esta ventana', command=close,
              font=('Segoe UI', 9), bg='#f6f3eb', fg='#53645d', relief='flat', cursor='hand2').pack()
    root.protocol('WM_DELETE_WINDOW', close)
    if auto_open:
        root.after(250, lambda: open_interface(service.url))
    try:
        root.mainloop()
    finally:
        service.close()


def self_test(report_path):
    """Exercise the packaged program without a key or any internet calls."""
    import tkinter as tk
    from groq_client import Usage

    report = {'version': server.VERSION, 'frozen': bool(getattr(sys, 'frozen', False)), 'checks': []}
    service = None
    try:
        root = tk.Tk()
        root.withdraw()
        root.iconbitmap(default=str(RESOURCE_ROOT / 'assets' / 'puente.ico'))
        root.update()
        root.destroy()
        report['checks'].append('Native window and bundled icon')
        usage = Usage(data_directory() / 'self-test-usage.json')
        usage.add(tokens=3)
        assert Usage(usage.path).snapshot()['tokens'] >= 3
        usage.path.unlink()
        report['checks'].append('Persistent counters outside extracted resources')
        service = Service(0)
        opener = local_opener()
        for route in (*server.STATIC.keys(), '/api/status'):
            with opener.open(service.url.rstrip('/') + route, timeout=5) as response:
                assert response.status == 200 and response.read()
        report['checks'].append('All bundled interface assets and HTTP status')
        assert existing_instance(service.port)
        second = Service(service.port)
        assert second.http is None and second.url == service.url
        second.close()
        report['checks'].append('Second launch reuses the running application')
        request = urllib.request.Request(service.url + 'api/connect', data=b'{}')
        try:
            opener.open(request, timeout=5)
        except urllib.error.HTTPError as error:
            assert error.code == 403
        else:
            raise AssertionError('Request without client header was accepted')
        report['checks'].append('Local request guard')
        from local_benchmark import benchmark
        if server.LOCAL.loader:
            server.LOCAL.loader.join(60)
        with server.LOCAL.lock:
            report['offline_inference'] = {language: benchmark(server.LOCAL, language) for language in ('ru', 'en')}
        report['checks'].append('Bundled Russian and English streaming recognition and local Spanish translation')
        report.update(ok=True, data_directory=str(data_directory()), resource_directory=str(RESOURCE_ROOT))
    except Exception as error:
        report.update(ok=False, error=f'{type(error).__name__}: {error}')
    finally:
        if service:
            service.close()
        target = Path(report_path).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return 0 if report['ok'] else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--self-test', metavar='REPORT_JSON')
    args = parser.parse_args()
    if args.self_test:
        return self_test(args.self_test)
    service = None
    try:
        service = Service()
        window(service, not args.no_browser)
        return 0
    except Exception:
        if service:
            service.close()
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,
            'No se pudo iniciar Puente. Extrae el ejecutable en una carpeta donde puedas guardar archivos y vuelve a intentarlo.',
            'Puente', 0x10)
        return 1


if __name__ == '__main__':
    sys.exit(main())
