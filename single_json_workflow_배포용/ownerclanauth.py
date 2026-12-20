import requests
import getpass

AUTH_URL = "https://auth.ownerclan.com/auth"

username = "sujin0442044"
password = "yoojin0920!"

# 인증 서버에 보낼 내용
data = {
    "service": "ownerclan",
    "userType": "seller",
    "username": username,
    "password": password,
}

response = requests.post(AUTH_URL, json=data)

print("결과 코드:", response.status_code)
print("응답 앞부분:", response.text[:60])
print("응답 전체:", response.text)