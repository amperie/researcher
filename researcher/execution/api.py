"""Private, single-operator execution API. The public authoring API stays separate."""
from contextlib import asynccontextmanager
import hmac
import json
import os
import secrets
from typing import Literal
from fastapi import FastAPI, Depends, Header, HTTPException, Query
from .queue import Conflict
from .sdk import Researcher, Submit, home


def create(folder,token,hosts=None,adapter=None,run=True):
    if len(token)<32:raise ValueError('Use a service secret of at least 32 characters')
    sdk=Researcher(folder,hosts=hosts,adapter=adapter)

    @asynccontextmanager
    async def lifespan(app):
        if run:
            with sdk.scheduler():yield
        else:yield

    def authenticate(authorization:str=Header(default='')):
        if not hmac.compare_digest(authorization.encode(),('Bearer '+token).encode()):
            raise HTTPException(401,'Valid execution token required')

    app=FastAPI(title='Researcher execution',version='1',lifespan=lifespan,
                dependencies=[Depends(authenticate)])
    app.state.sdk=sdk

    @app.get('/v1/tasks')
    def tasks():return sdk.tasks()

    @app.get('/v1/workers')
    def workers():return sdk.workers()

    @app.post('/v1/jobs',status_code=202)
    def submit(body:Submit):
        try:return sdk.submit_request(body).status()
        except Conflict as e:raise HTTPException(409,str(e))
        except KeyError:raise HTTPException(404,'Unknown dependency')
        except ValueError as e:raise HTTPException(422,str(e))

    @app.get('/v1/jobs')
    def listing(limit:int=Query(100,ge=1,le=500)):
        return sdk.jobs(limit)

    @app.get('/v1/jobs/{job}')
    def detail(job:str):
        try:return sdk.job(job).status()
        except KeyError:raise HTTPException(404,'Unknown job')

    @app.get('/v1/jobs/{job}/events')
    def events(job:str):
        try:return sdk.job(job).events()
        except KeyError:raise HTTPException(404,'Unknown job')

    @app.post('/v1/jobs/{job}/{action}')
    def control(job:str,action:Literal['cancel','resume','priority'],priority:int|None=Query(None,ge=-100,le=100)):
        try:
            ref=sdk.job(job)
            if action=='priority':
                if priority is None:raise HTTPException(422,'Priority required')
                return ref.prioritize(priority).status()
            return (ref.cancel() if action=='cancel' else ref.resume()).status()
        except KeyError:raise HTTPException(404,'Unknown job')
        except Conflict as e:raise HTTPException(409,str(e))
    return app


def main():
    import uvicorn
    folder=home()
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    config=json.loads((folder/'config.json').read_bytes())
    secret=folder/'token'
    if not secret.exists():
        with os.fdopen(os.open(secret,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w') as out:
            out.write(secrets.token_urlsafe(48))
    app=create(folder,secret.read_text().strip())
    uvicorn.run(app,host='127.0.0.1',port=config.get('port',8092),access_log=False)


if __name__=='__main__':main()
