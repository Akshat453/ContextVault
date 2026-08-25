import requests

url = "http://localhost:8000/api/search/"

payload = {
    "query": "What is Docker?"
}

for i in range(21):
    r = requests.post(url, json=payload)
    print(f"{i+1}: {r.status_code}")