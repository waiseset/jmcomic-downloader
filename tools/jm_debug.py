import os
import traceback
from jmcomic import JmOption

USER, PWD = os.environ.get("JM_USER", "YOUR_JM_USER"), os.environ.get("JM_PWD", "YOUR_JM_PASSWORD")
c = JmOption.default().new_jm_client()
r = c.login(USER, PWD)
print("login resp:", r.is_success, r.http_code)
print("model:", r.model() if callable(getattr(r, "model", None)) else r.model)
print("cookies:", c.get_cookies())
try:
    p = c.favorite_folder(page=1)
    print("page1 ok total:", p.total, "count:", len(p.content))
    print("first:", p.content[0][0], p.content[0][1].get("name")[:40])
except Exception as e:
    print("page1 fail:", type(e).__name__, e)
    print("cookies now:", c.get_cookies())
