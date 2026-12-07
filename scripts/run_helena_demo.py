"""Run the authorized fictional browser demo on a separate loopback port."""
import os
import uvicorn

if __name__ == '__main__':
    os.environ['LISA_INTERNAL_DEMO'] = 'helena'
    uvicorn.run('main:app', host='127.0.0.1', port=8381, reload=False)
