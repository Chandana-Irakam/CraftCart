from pathlib import Path
from django.conf import settings
from django.http import FileResponse, Http404

def frontend(request,path=''):
    root=(settings.BASE_DIR/'frontend_dist').resolve()
    requested=(root/path).resolve()
    if not requested.is_relative_to(root): raise Http404()
    if path and requested.is_file():
        return FileResponse(requested.open('rb'))
    if (root/'index.html').is_file():
        return FileResponse((root/'index.html').open('rb'),content_type='text/html')
    raise Http404('Build the frontend or run Vite on port 5173.')
