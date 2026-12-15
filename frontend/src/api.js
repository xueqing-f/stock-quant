export const isPages = location.origin === 'https://xueqing-f.github.io'
const key = 'quant-local-api-v11'
const allowed = /^http:\/\/(127\.0\.0\.1|localhost):8000\/?$/
export function apiAddress(){
  let saved='';try{saved=localStorage.getItem(key)||''}catch{}
  return allowed.test(saved)?saved.replace(/\/$/,''):(isPages?'http://127.0.0.1:8000':'')
}
export function setApiAddress(value){
  const s=value.trim();if(s&&!allowed.test(s))throw Error('仅允许 http://127.0.0.1:8000 或 http://localhost:8000')
  localStorage.setItem(key,s)
}
export async function apiFetch(path,options={}){
  if(!path.startsWith('/api/'))throw Error('Invalid API path')
  const base=apiAddress(), headers=new Headers(options.headers||{})
  if(isPages)headers.set('X-Quant-Client','pages-v11')
  try{return await fetch(base+path,{...options,headers,credentials:'omit',redirect:'error',...(base?{targetAddressSpace:'loopback'}:{})})}
  catch(e){if(e.name==='AbortError'||e.name==='TimeoutError')throw e;throw Error('无法连接本地后端：确认 Wind 与 Python 已启动；若使用 GitHub Pages，请允许浏览器访问本地网络，或尝试 Chrome。')}
}
