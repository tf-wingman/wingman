import os
import resource
import uvicorn

if __name__ == '__main__':
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    desired = 32768 if hard == resource.RLIM_INFINITY else min(32768, hard)
    if soft < desired:
        resource.setrlimit(resource.RLIMIT_NOFILE, (desired, hard))
    uvicorn.run('wingman.app:create_app', factory=True, host='127.0.0.1',
                port=int(os.environ.get('WINGMAN_PORT', '4520')), log_level='warning')
