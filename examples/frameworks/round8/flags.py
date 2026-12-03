from fastapi.responses import JSONResponse as Response

def encode(flags):
    return Response(content=flags).body.decode('utf-8')
