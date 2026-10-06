// 房间号：4 位，去掉容易混淆的 0 O 1 I L。格式与后端 realtime.py 的 ROOM_CODE 一致
const ALPHABET = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'
const VALID = /^[A-HJKMNP-Z2-9]{4}$/

let generated = null

export const isValidRoom = (code) => typeof code === 'string' && VALID.test(code)

// 地址里带了合法的 ?room= 就用它，否则本页面生成一个（同一页面内的家长端和驾驶舱共用）
export function resolveRoom(query) {
  const fromUrl = typeof query?.room === 'string' ? query.room.toUpperCase() : ''
  if (isValidRoom(fromUrl)) return fromUrl
  if (!generated) {
    const bytes = crypto.getRandomValues(new Uint8Array(4))
    generated = [...bytes].map((b) => ALPHABET[b % ALPHABET.length]).join('')
  }
  return generated
}
