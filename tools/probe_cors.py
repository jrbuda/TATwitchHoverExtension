import json, ssl, urllib.request, sys

ctx = ssl.create_default_context()
def get(url):
    req = urllib.request.Request(url, headers={
        "Origin": "https://abc123.ext-twitch.tv",
        "User-Agent": "Mozilla/5.0 (POC CORS probe)",
    })
    with urllib.request.urlopen(req, timeout=30, context=ctx) as r:
        return r.status, dict(r.headers), r.read()

for url in ("https://ddragon.leagueoflegends.com/api/versions.json",
            "https://ddragon.leagueoflegends.com/cdn/16.20.1/data/en_US/champion.json"):
    try:
        st, hd, body = get(url)
        print(f"{st}  {url}")
        print("   ACAO:", hd.get("Access-Control-Allow-Origin"))
        print("   CT  :", hd.get("Content-Type"), " bytes:", len(body))
        if url.endswith("versions.json"):
            print("   newest:", json.loads(body)[0])
        else:
            print("   champions:", len(json.loads(body)["data"]))
    except Exception as e:
        print(f"FAIL {url}: {type(e).__name__}: {e}")
