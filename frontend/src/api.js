export const isPages = location.origin === 'https://xueqing-f.github.io'
export function apiAddress(){ return '' }
export function setApiAddress(value){
  if(value.trim() && value.trim().replace(/\/$/,'') !== location.origin) throw Error('本地工作台使用同源 API，请留空。')
}
export async function apiFetch(path,options={}){
  if(!path.startsWith('/api/')) throw Error('Invalid API path')
  if(isPages) throw Error('公网网页仅供展示，请启动本机服务并访问 http://127.0.0.1:8000/')
  try { return await fetch(path,{...options,credentials:'omit',redirect:'error'}) }
  catch(e){if(e.name==='AbortError'||e.name==='TimeoutError')throw e;throw Error('无法连接本地后端，请检查 Wind 与 Python 是否运行。')}
}
