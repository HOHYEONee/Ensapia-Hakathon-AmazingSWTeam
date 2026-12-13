"""FastAPI entry point. Serves the JSON API and the static frontend from one process.

    python -m uvicorn backend.app:app --port 8000
"""
from pathlib import Path
import secrets

from fastapi import Body, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from contracts import ContractError

from . import character, game
from .presets import preset_list
from .results import ResultRecorder
from .preferences import PreferenceSessions, COOKIE, TTL
from .service import AnalysisError, TradeService

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"
MAX_BODY = 256 * 1024     # the largest valid TradeRequest is a few KB
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; "
       "connect-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")


def create_app(analyzer=None, recorder=None):
    app = FastAPI(title="Livly trade helper", version="1.0.0", docs_url="/api/docs", redoc_url=None)
    service = TradeService(analyzer)
    recorder = recorder or ResultRecorder()
    app.state.service, app.state.recorder = service, recorder
    preferences = PreferenceSessions(service)

    def cookie(request, response, value):
        response.set_cookie(COOKIE, value, max_age=TTL, httponly=True, samesite="strict",
                            secure=request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https")

    @app.middleware("http")
    async def harden(request, call_next):
        size = request.headers.get("content-length", "")
        if request.method == "POST" and size.isdigit() and int(size) > MAX_BODY:
            return JSONResponse(status_code=413, content={
                "error": "too_large", "detail": f"request body over {MAX_BODY} bytes",
                "message": "요청이 너무 커요. 입력을 줄여서 다시 시도해 주세요."})
        response = await call_next(request)
        path = request.url.path
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if path.startswith("/api/"):
            if path != "/api/docs":
                response.headers.setdefault("Cache-Control", "no-store")
        else:
            response.headers.setdefault("Content-Security-Policy", CSP)
            # Character frames never change within a release; scripts and styles must revalidate
            # so a redeploy is picked up immediately.
            response.headers.setdefault("Cache-Control", "public, max-age=86400" if path.startswith("/mascot/assets/")
                                        else "no-cache")
        return response

    @app.exception_handler(ContractError)
    async def contract_error(_, exc):
        return JSONResponse(status_code=422, content={
            "error": "contract", "detail": str(exc),
            "message": "입력이 공통 계약 v1.1과 맞지 않아요. 입력을 다시 확인해 주세요."})

    @app.exception_handler(AnalysisError)
    async def analysis_error(_, exc):
        return JSONResponse(status_code=502, content={
            "error": "analysis", "detail": str(exc),
            "message": "분석 모듈이 응답하지 못했어요. 결과를 지어내지 않고 여기서 멈췄어요."})

    @app.get("/api/health")
    def health():
        return {"status": "ok", "mode": service.mode["kind"]}

    @app.get("/api/meta")
    def meta():
        return {**service.meta(), "personalization_connected": preferences.enabled or recorder.sink is not None,
                "explicit_preference_feedback": preferences.enabled}

    @app.get("/api/items")
    def items():
        return {"items": service.item_list()}

    @app.get("/api/presets")
    def presets():
        return {"presets": preset_list(), "note": "시연용 합성 프로필입니다. 아이템은 실제 데이터셋의 100종입니다."}

    @app.post("/api/analyze")
    def analyze(request: Request, response: Response, trade_request: dict = Body(...)):
        view = service.analyze(trade_request)
        if preferences.enabled:
            sid, personal = preferences.attach(request.cookies.get(COOKIE), view)
            cookie(request, response, sid)
            view["personalization"] = personal
        return view

    @app.post("/api/preferences")
    def preference_feedback(request: Request, payload: dict = Body(...)):
        try:
            return preferences.feedback(request.cookies.get(COOKIE), payload.get("token"), payload.get("decision"))
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/results")
    def results(request: Request, response: Response, payload: dict = Body(...)):
        try:
            result, analysis = payload["trade_result"], payload["trade_analysis"]
        except (KeyError, TypeError):
            raise HTTPException(422, "trade_result and trade_analysis are required") from None
        owner = request.cookies.get(COOKIE)
        # Prefer the analysis this server produced for this browser session over the copy the
        # client sends back; the client copy is only a fallback (Mock mode, or after a restart).
        held = preferences.analysis_for(owner, result.get("trade_id")) if isinstance(result, dict) else None
        if held is not None:
            analysis = held
        service.validate_result(result, analysis)
        trade_request = payload.get("trade_request")
        if trade_request is not None:
            service.validator.validate("trade_request", trade_request)
            if trade_request["trade_id"] != result["trade_id"]:
                raise ContractError("trade_id: request must refer to the same trade")
        if not owner:
            owner = secrets.token_urlsafe(32)
            cookie(request, response, owner)
        receipt = recorder.record(result, analysis, trade_request, owner=owner)
        receipt["analysis_source"] = "server_session" if held is not None else "client_supplied"
        return {"trade_result": result, "receipt": receipt,
                "character": character.result_reaction(result["result"], analysis),
                # Only this browser session's records: a trade ID alone must not expose another visitor's history.
                "history": recorder.history(result["trade_id"], owner=owner)}

    # Game-native flow (/api/game/*) and its inspector (/api/tech/*). Same service, same sessions.
    game.register(app, service, preferences, recorder, cookie)

    def page(name):
        return FileResponse(FRONTEND / name, headers={"Cache-Control": "no-cache"})

    @app.get("/")
    def index():            # general mode: partner, items and the buddy
        return page("play.html")

    @app.get("/tech")
    def tech():             # technical demo mode: the same analysis, opened up
        return page("tech.html")

    @app.get("/classic")
    def classic():          # the earlier analysis dashboard, kept as part of the technical mode
        return page("index.html")

    app.mount("/", StaticFiles(directory=FRONTEND), name="frontend")
    return app


app = create_app()
