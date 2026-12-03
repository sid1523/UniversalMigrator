from fastapi import FastAPI
app = FastAPI()

@app.get('/hello/{value}')
def hello(value: str):
    return {'message': value}
