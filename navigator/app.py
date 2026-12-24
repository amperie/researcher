"""Both entry points serve the same workspace."""
from web.app import app
from .routes import install,answer_model,collect

def create_app(loader=collect,answer=answer_model):
    from fastapi import FastAPI
    from fastapi.staticfiles import StaticFiles
    from web.app import STATIC_ROOT,index,semantic_workspace
    from web.progress import router
    custom=FastAPI()
    custom.mount('/static',StaticFiles(directory=STATIC_ROOT))
    custom.get('/')(index)
    custom.get('/ui')(semantic_workspace)
    custom.include_router(router)
    from web.ui_api import router as presentation_router
    custom.include_router(presentation_router)
    custom.state.presentation_records_enabled = False
    install(custom,loader,answer)
    return custom
