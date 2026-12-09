# DocSeek — Copyright (c) 2026 reizel — MIT License (LICENSE 파일 참고)
# 본 제품은 한글과컴퓨터의 한/글 문서 파일(.hwp) 공개 문서를 참고하여 개발하였습니다.
"""AES-128 ECB 복호화 (배포용 hwp 문서용). cryptography 패키지가 있으면 그것을 쓰고, 없으면 순수 파이썬."""

try:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

    def aes128_ecb_decrypt(key: bytes, data: bytes) -> bytes:
        n = len(data) - len(data) % 16
        d = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
        return d.update(data[:n]) + d.finalize()

except Exception:  # pragma: no cover - 순수 파이썬 경로
    def _xt(a):
        return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else a << 1

    def _mul(a, b):
        r = 0
        while b:
            if b & 1:
                r ^= a
            a = _xt(a)
            b >>= 1
        return r

    SBOX = [0] * 256
    INV = [0] * 256
    p = q = 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ ((q << 1) | (q >> 7)) & 0xFF ^ ((q << 2) | (q >> 6)) & 0xFF ^ ((q << 3) | (q >> 5)) & 0xFF ^ ((q << 4) | (q >> 4)) & 0xFF
        x = (x ^ 0x63) & 0xFF
        SBOX[p] = x
        INV[x] = p
        if p == 1:
            break
    SBOX[0] = 0x63
    INV[0x63] = 0
    M9 = [_mul(i, 9) for i in range(256)]
    MB = [_mul(i, 11) for i in range(256)]
    MD = [_mul(i, 13) for i in range(256)]
    ME = [_mul(i, 14) for i in range(256)]

    def _expand(key):
        w = list(key)
        rc = 1
        for i in range(4, 44):
            t = w[(i - 1) * 4:i * 4]
            if i % 4 == 0:
                t = [SBOX[t[1]] ^ rc, SBOX[t[2]], SBOX[t[3]], SBOX[t[0]]]
                rc = _xt(rc)
            w += [w[(i - 4) * 4 + j] ^ t[j] for j in range(4)]
        return [w[r * 16:(r + 1) * 16] for r in range(11)]

    def _dec_block(s, rk):
        s = [s[i] ^ rk[10][i] for i in range(16)]
        for rnd in range(9, -1, -1):
            # InvShiftRows
            s = [s[0], s[13], s[10], s[7], s[4], s[1], s[14], s[11],
                 s[8], s[5], s[2], s[15], s[12], s[9], s[6], s[3]]
            s = [INV[b] for b in s]
            k = rk[rnd]
            s = [s[i] ^ k[i] for i in range(16)]
            if rnd:
                o = []
                for c in range(4):
                    a0, a1, a2, a3 = s[c * 4:c * 4 + 4]
                    o += [ME[a0] ^ MB[a1] ^ MD[a2] ^ M9[a3],
                          M9[a0] ^ ME[a1] ^ MB[a2] ^ MD[a3],
                          MD[a0] ^ M9[a1] ^ ME[a2] ^ MB[a3],
                          MB[a0] ^ MD[a1] ^ M9[a2] ^ ME[a3]]
                s = o
        return bytes(s)

    def aes128_ecb_decrypt(key: bytes, data: bytes) -> bytes:
        rk = _expand(key)
        out = bytearray()
        for i in range(0, len(data) - 15, 16):
            out += _dec_block(list(data[i:i + 16]), rk)
        return bytes(out)
