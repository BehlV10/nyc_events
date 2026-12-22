"""Serve the built pages for the pictures; demo.html gets the limits a claude.ai page runs under."""
import http.server
import sys

CDN = "https://unpkg.com https://cdnjs.cloudflare.com https://cdn.jsdelivr.net/npm/"
CSP = (f"default-src 'none'; script-src 'self' 'unsafe-inline' 'unsafe-eval' {CDN}; style-src 'self' 'unsafe-inline' {CDN}; img-src 'self' data: blob:; "
       f"font-src data: {CDN}; connect-src 'self'; worker-src 'self' blob:")


class H(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        if self.path.startswith("/demo"):
            self.send_header("Content-Security-Policy", CSP)
        super().end_headers()

    def log_message(self, *a):
        pass


http.server.ThreadingHTTPServer(("127.0.0.1", int(sys.argv[2])), lambda *a: H(*a, directory=sys.argv[1])).serve_forever()
