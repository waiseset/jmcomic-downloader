import os
import sys, traceback
from jmcomic import JmOption, JmModuleConfig

USER = os.environ.get("JM_USER", "YOUR_JM_USER")
PWD = os.environ.get("JM_PWD", "YOUR_JM_PASSWORD")

def main():
    option = JmOption.default()
    client = option.new_jm_client()
    try:
        resp = client.login(USER, PWD)
        print("LOGIN OK model:", resp.model)
        print("cookies keys:", list(client.get_cookies().keys()))
    except Exception as e:
        print("LOGIN FAIL:", type(e).__name__, e)
        traceback.print_exc()
        return

    try:
        page = client.favorite_folder(page=1)
        print("total:", getattr(page, "total", None), "page_count:", getattr(page, "page_count", None))
        print("folders:", [(f.folder_id, f.name, f.count) for f in getattr(page, "folder_list", [])])
        for a in getattr(page, "content", [])[:10]:
            print("album:", a.album_id, a.title)
    except Exception as e:
        print("FAVORITE FAIL:", type(e).__name__, e)
        traceback.print_exc()

if __name__ == "__main__":
    main()
