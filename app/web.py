"""Ce folosesc toate rutele: citirea corpului JSON și erorile afișabile."""
from fastapi import HTTPException, Request


def _err(e: Exception, status: int = 400):
    raise HTTPException(status_code=status, detail=str(e))


async def _body(request: Request) -> dict:
    try:
        d = await request.json()
    except Exception:
        _err(ValueError("Date invalide (se aștepta JSON)."))
    if not isinstance(d, dict):
        _err(ValueError("Date invalide (se aștepta un obiect JSON)."))
    return d
