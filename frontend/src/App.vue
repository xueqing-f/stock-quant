<script setup>
import { apiFetch, apiAddress, setApiAddress, isPages } from './api.js'
import { computed, ref, onMounted, onUnmounted } from 'vue'
import Kline from './Kline.vue'
import Research from './Research.vue'

const defaults = [
  {code:'000001.SZ',name:'平安银行'}, {code:'600519.SH',name:'贵州茅台'},
  {code:'601398.SH',name:'工商银行'}, {code:'300750.SZ',name:'宁德时代'},
  {code:'002594.SZ',name:'比亚迪'}
]
const key = 'stock-quant-pool-v02'
function readPool() {
  try {
    const saved = JSON.parse(localStorage.getItem(key))
    if (Array.isArray(saved)) return saved.filter(x => x && /^[0-9]{6}\.(SH|SZ|BJ)$/.test(x.code) && typeof x.name === 'string').slice(0,50)
  } catch {}
  return defaults
}
const pool = ref(readPool()), quotes = ref({}), search = ref('')
const selected = ref(pool.value[0]?.code || '')
const selectedStock = computed(() => pool.value.find(s=>s.code===selected.value)||pool.value[0])
const newCode = ref(''), newName = ref(''), poolError = ref(''), error = ref('')
const loading = ref(false), interval = ref(0), lastUpdate = ref(''), stale = ref(false)
const sortKey = ref('code'), descending = ref(false), page = ref('行情监测')
let timer, controller, disposed = false, generation = 0
const menus = ['行情监测','股票池管理','量化因子库','策略配置','投资机会','历史回测','组合优化','风险管理']
function savePool() {
  try { localStorage.setItem(key, JSON.stringify(pool.value)); poolError.value = '' }
  catch { poolError.value = '浏览器无法保存股票池，本次修改仅在当前页面有效。' }
}
function numeric(v) { return typeof v === 'number' && Number.isFinite(v) }
function change(q) { return numeric(q.rt_latest) && numeric(q.rt_open) && q.rt_open > 0 ? (q.rt_latest/q.rt_open-1)*100 : null }
const rows = computed(() => pool.value.map(s => {
  const q = quotes.value[s.code]?.quote || {}
  return {...s, latest:q.rt_latest ?? null, open:q.rt_open ?? null, high:q.rt_high ?? null, low:q.rt_low ?? null, volume:q.rt_vol ?? null, change:change(q), time:quotes.value[s.code]?.time || ''}
}))
const stats = computed(() => ({up:rows.value.filter(r=>r.change>0).length,down:rows.value.filter(r=>r.change<0).length,flat:rows.value.filter(r=>r.change===0).length,missing:rows.value.filter(r=>r.change===null).length}))
const visible = computed(() => {
  const s = search.value.trim().toLowerCase()
  return rows.value.filter(r=>!s||r.code.toLowerCase().includes(s)||r.name.toLowerCase().includes(s)).sort((a,b)=>{
    const x=a[sortKey.value], y=b[sortKey.value]
    if(x==null) return y==null?0:1
    if(y==null) return -1
    const cmp=typeof x==='number' ? x-y : String(x).localeCompare(String(y))
    return descending.value?-cmp:cmp
  })
})
function sortBy(k){ if(sortKey.value===k) descending.value=!descending.value; else {sortKey.value=k;descending.value=!['code','name'].includes(k)} }
function fmt(v,d=2){return numeric(v)?v.toLocaleString('en-US',{minimumFractionDigits:d,maximumFractionDigits:d}):'—'}
function pct(v){return numeric(v)?`${v>0?'+':''}${v.toFixed(2)}%`:'—'}
function tone(v){return v>0?'up':v<0?'down':''}
function addStock(){
  const c=newCode.value.trim().toUpperCase()
  if(!/^[0-9]{6}\.(SH|SZ|BJ)$/.test(c)){poolError.value='请输入完整代码，例如 600519.SH';return}
  if(pool.value.some(x=>x.code===c)){poolError.value='该股票已在股票池中';return}
  if(pool.value.length>=50){poolError.value='本版本股票池上限为50只';return}
  pool.value=[...pool.value,{code:c,name:newName.value.trim()||c}]
  newCode.value='';newName.value='';savePool(); refresh(true)
}
function addFromDirectory(s){if(pool.value.length>=50||pool.value.some(x=>x.code===s.code))return;pool.value=[...pool.value,s];savePool();refresh(true)}
function removeStock(c){pool.value=pool.value.filter(s=>s.code!==c);savePool();refresh(true)}
async function refresh(force=false){
  if(disposed || (loading.value&&!force))return
  const id=++generation
  controller?.abort()
  if(!pool.value.length){quotes.value={};loading.value=false;lastUpdate.value='';error.value='';stale.value=false;return}
  const request=new AbortController();controller=request
  loading.value=true;error.value=''
  const timeout=setTimeout(()=>request.abort(),20000)
  try{
    const res=await apiFetch('/api/quotes?codes='+encodeURIComponent(pool.value.map(s=>s.code).join(',')),{signal:request.signal})
    if(!res.ok){const data=await res.json().catch(()=>({}));throw new Error(data.detail||`HTTP ${res.status}`)}
    const data=await res.json()
    if(id!==generation||disposed)return
    if(!Array.isArray(data.rows))throw new Error('返回数据格式异常')
    quotes.value=Object.fromEntries(data.rows.map(r=>[r.code,r]))
    lastUpdate.value=new Date().toLocaleTimeString('zh-CN',{hour12:false})
    stale.value=false
  }catch(e){if(id===generation&&!disposed){error.value=e.name==='AbortError'?'请求超时：请检查 Wind 与后端是否正常。':e.message;stale.value=true}}
  finally{clearTimeout(timeout);if(id===generation&&!disposed)loading.value=false}
}
function changeInterval(){clearInterval(timer);if(interval.value>0)timer=setInterval(()=>refresh(),interval.value*1000)}
const connection = ref('未检测'), historyStatus = ref('未检测'), checking = ref(false)
const address = ref(apiAddress())
async function checkConnection(testHistory=false){
  if(checking.value)return
  checking.value=true
  try{
    const r=await apiFetch('/api/health',{signal:AbortSignal.timeout(10000)})
    if(!r.ok)throw Error('HTTP '+r.status)
    const d=await r.json()
    if(d.version!=='1.1')throw Error('后端版本不匹配，请重启 V1.1')
    connection.value=`后端 ${d.version} 正常 · Wind ${d.wind?'已连接':'未连接'} · AKShare ${d.akshare_installed?'已安装':'未安装'}`
    if(testHistory){
      historyStatus.value='检测中…'
      const h=await apiFetch('/api/health/history',{signal:AbortSignal.timeout(30000)})
      const v=await h.json()
      if(!h.ok)throw Error(v.detail||'历史数据请求失败')
      historyStatus.value=`历史行情正常：${v.rows} 根，最近 ${v.last}`
    }
  }catch(e){if(testHistory)historyStatus.value=e.message;else connection.value=e.message}
  finally{checking.value=false}
}
function saveAddress(){try{setApiAddress(address.value);address.value=apiAddress();connection.value='未检测';historyStatus.value='未检测';checkConnection();refresh(true)}catch(e){connection.value=e.message}}
onMounted(()=>{if(!isPages) {checkConnection();refresh()} })
onUnmounted(()=>{disposed=true;clearInterval(timer);controller?.abort()})
const columns=[['name','股票名称'],['code','代码'],['latest','最新价'],['change','较开盘'],['open','开盘价'],['high','最高价'],['low','最低价'],['volume','成交量']]
</script>

<template>
  <div class="shell">
    <aside><div class="brand">QUANT<span>RESEARCH TERMINAL / V1.1</span></div>
      <nav><button v-for="m in menus" :key="m" :class="{active:page===m}" @click="page=m">{{m}}</button></nav>
      <div class="sidefoot">WIND CLIENT API<br>本地研究工作台</div>
    </aside>
    <main>
      <header><div><div class="eyebrow">MARKET INTELLIGENCE</div><h1>{{page}}</h1><p>股票量化投研平台 · A股</p></div><span class="status" :class="{bad:stale}">{{loading?'请求中':stale?'取数异常':lastUpdate?'请求成功':'未取数'}}</span></header>
      <section class="panel" style="margin-bottom:14px">
        <div class="sectionhead"><h2>数据连接</h2><span class="muted">{{isPages?'GitHub Pages · 本机后端':'本地开发模式'}}</span></div>
        <div class="controls"><input v-model="address" aria-label="API地址" placeholder="留空使用自动地址"><button class="period" @click="saveAddress">保存地址并连接</button><button class="primary" :disabled="checking" @click="checkConnection();refresh()">检测连接 / 获取行情</button><button class="period" :disabled="checking" @click="checkConnection(true)">检测历史数据</button></div>
        <p class="note">{{connection}} · {{historyStatus}}</p><p v-if="isPages" class="note">请在本机启动 Wind 与 Python；浏览器询问本地网络权限时选择允许。地址仅允许本机回环接口。</p>
      </section>
      <template v-if="['行情监测','股票池管理'].includes(page)">
        <div class="stats"><div v-for="item in [['监测股票',pool.length,''],['较开盘上涨',stats.up,'up'],['较开盘下跌',stats.down,'down'],['平盘',stats.flat,''],['无法计算',stats.missing,'']]" :key="item[0]"><span>{{item[0]}}</span><strong :class="item[2]">{{item[1]}}</strong></div></div>
        <section class="panel">
          <div class="sectionhead"><h2>自定义股票池 <small>{{pool.length}} / 50</small></h2><span class="muted">浏览器本地保存</span></div>
          <form class="controls" @submit.prevent="addStock"><input v-model="newCode" placeholder="证券代码 600519.SH" aria-label="股票代码"><input v-model="newName" placeholder="股票名称（选填）" aria-label="股票名称"><button class="primary" type="submit">+ 添加股票</button></form>
          <p v-if="poolError" class="error">{{poolError}}</p>
          <div class="tags"><div v-for="s in pool" :key="s.code">{{s.name}} <small>{{s.code}}</small><button @click="removeStock(s.code)" :aria-label="'删除 '+s.code">×</button></div><span v-if="!pool.length" class="muted">股票池为空</span></div>
        </section>
        <section class="panel">
          <div class="sectionhead"><h2>行情列表</h2><span class="muted">页面最近成功取数：{{lastUpdate||'—'}}</span></div>
          <div class="controls"><input v-model="search" placeholder="搜索名称 / 代码" aria-label="搜索股票"><select v-model.number="interval" @change="changeInterval" aria-label="刷新频率"><option :value="0">手动刷新</option><option v-for="n in [5,10,30,60]" :key="n" :value="n">每 {{n}} 秒</option></select><button class="primary" :disabled="loading||!pool.length" @click="refresh()">{{loading?'获取中…':'刷新行情'}}</button></div>
          <p v-if="error" class="error">{{error}} {{stale&&lastUpdate?'下方为上次成功取数结果。':''}}</p>
          <div class="tablewrap"><table><thead><tr><th v-for="[k,label] in columns" :key="k"><button @click="sortBy(k)">{{label}} {{sortKey===k?(descending?'▼':'▲'):'↕'}}</button></th></tr></thead><tbody><tr v-for="r in visible" :key="r.code"><td><button class="stocklink" @click="selected=r.code">{{r.name}}</button></td><td class="muted">{{r.code}}</td><td class="price">{{fmt(r.latest)}}</td><td :class="tone(r.change)">{{pct(r.change)}}</td><td>{{fmt(r.open)}}</td><td>{{fmt(r.high)}}</td><td>{{fmt(r.low)}}</td><td>{{fmt(r.volume,0)}}</td></tr><tr v-if="!visible.length"><td colspan="8" class="muted">暂无符合条件的股票</td></tr></tbody></table></div>
          <p class="note">较开盘 = 最新价 ÷ 开盘价 − 1，非较昨收涨跌幅。缺失值显示为 —，不计入涨跌统计。非交易时段可能返回最近行情；请求成功不代表行情刚刚成交。请根据 Wind 调用额度选择刷新频率。</p>
        </section>
        <Kline v-if="selectedStock && (!isPages || lastUpdate) && page==='行情监测'" :code="selectedStock.code" :name="selectedStock.name" />
      </template>
      <Research v-show="page!=='行情监测'" :page="page" :pool="pool" @add="addFromDirectory" />
    </main>
  </div>
</template>
