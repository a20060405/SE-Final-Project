from pwdlib import PasswordHash

password_hasher = PasswordHash.recommended()


# 將密碼轉換成雜湊值
def hash_password(password):
    return password_hasher.hash(password)


# 驗證使用者密碼
def verify_password(password, hashed_password):
    return password_hasher.verify(
        password,
        hashed_password
    )