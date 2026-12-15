<script setup>
import { computed, ref, onMounted, onUnmounted } from 'vue'
import Kline from './Kline.vue'
import Research from './Research.vue'
import Workspace from './Workspace.vue'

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
const groups = [
  ['个股研究',['行情监测','个股研究']],
  ['策略研究',['策略研究','历史回测','多股回测']],
  ['投资机会',['投资机会','投资决策']],
  ['组合管理',['持仓管理','组合优化']],
  ['投资复盘',['投资复盘']],
  ['数据管理',['数据中心']]
]
const labels={'行情监测':'股票池与行情','个股研究':'基本面与估值','策略研究':'策略与因子','历史回测':'单股回测','多股回测':'多股回测','投资机会':'筛选与排序','投资决策':'价格与收益测算','持仓管理':'持仓与监测','组合优化':'组合优化与风险','投资复盘':'交易与收益归因','数据中心':'数据源与数据库'}
const group=computed(()=>groups.find(g=>g[1].includes(page.value))||groups[0])
const legacyPages=['历史回测','组合优化']
function navigate(p){if(groups.some(g=>g[1].includes(p)))page.value=p}
const researchCode=ref('')
function selectResearch(c){researchCode.value=c;selected.value=c}
const individualCode=computed(()=>researchCode.value||selected.value||'000001.SZ')
const individualName=computed(()=>pool.value.find(x=>x.code===individualCode.value)?.name||individualCode.value)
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
    const res=await fetch('/api/quotes?codes='+encodeURIComponent(pool.value.map(s=>s.code).join(',')),{signal:request.signal})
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
onMounted(()=>refresh())
onUnmounted(()=>{disposed=true;clearInterval(timer);controller?.abort()})
const columns=[['name','股票名称'],['code','代码'],['latest','最新价'],['change','较开盘'],['open','开盘价'],['high','最高价'],['low','最低价'],['volume','成交量']]
</script>

<template>
  <div class="shell">
    <aside><div class="brand">QUANT<span>RESEARCH TERMINAL / V2.1</span></div>
      <nav><button v-for="g in groups" :key="g[0]" :class="{active:group[0]===g[0]}" @click="navigate(g[1][0])">{{g[0]}}</button></nav>
      <div class="sidefoot">WIND CLIENT API<br>本地研究工作台</div>
    </aside>
    <main>
      <header><div><div class="eyebrow">INVESTMENT RESEARCH</div><h1>{{group[0]}}</h1><p>股票量化投研平台 · A股</p></div><span class="status" :class="{bad:stale}">{{loading?'请求中':stale?'取数异常':lastUpdate?'请求成功':'未取数'}}</span></header>
      <div class="controls workspace-tabs" v-if="group[1].length>1"><button v-for="p in group[1]" :key="p" :class="['period',{chosen:page===p}]" @click="navigate(p)">{{labels[p]}}</button></div>
      <template v-if="page==='行情监测'">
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
          <div class="tablewrap"><table><thead><tr><th v-for="[k,label] in columns" :key="k"><button @click="sortBy(k)">{{label}} {{sortKey===k?(descending?'▼':'▲'):'↕'}}</button></th></tr></thead><tbody><tr v-for="r in visible" :key="r.code"><td><button class="stocklink" @click="selected=r.code;researchCode=r.code">{{r.name}}</button></td><td class="muted">{{r.code}}</td><td class="price">{{fmt(r.latest)}}</td><td :class="tone(r.change)">{{pct(r.change)}}</td><td>{{fmt(r.open)}}</td><td>{{fmt(r.high)}}</td><td>{{fmt(r.low)}}</td><td>{{fmt(r.volume,0)}}</td></tr><tr v-if="!visible.length"><td colspan="8" class="muted">暂无符合条件的股票</td></tr></tbody></table></div>
          <p class="note">较开盘 = 最新价 ÷ 开盘价 − 1，非较昨收涨跌幅。缺失值显示为 —，不计入涨跌统计。非交易时段可能返回最近行情；请求成功不代表行情刚刚成交。请根据 Wind 调用额度选择刷新频率。</p>
        </section>
        <div class="controls"><input v-model="researchCode" placeholder="K线证券代码（如 000001.SZ）"><span class="muted">当前研究：{{individualCode}}</span></div>
        <Kline v-if="/^[0-9]{6}\.(SH|SZ|BJ)$/.test(individualCode)" :code="individualCode" :name="individualName" />
      </template>
      <section v-if="page==='个股研究'" class="panel"><div class="controls"><input v-model="researchCode" placeholder="输入完整证券代码，如 000001.SZ"><select v-model="researchCode"><option value="">选择自选股</option><option v-for="s in pool" :key="s.code" :value="s.code">{{s.name}} {{s.code}}</option></select><button class="period" @click="navigate('行情监测')">查看该股K线</button></div></section>
      
      <Workspace v-show="!legacyPages.includes(page)&&page!=='行情监测'" :page="page" :pool="pool" :quotes="quotes" :selected="individualCode" @select="selectResearch" @add="addFromDirectory" @navigate="navigate" />
      <Research v-if="legacyPages.includes(page)" :key="page" :page="page==='在线机会扫描'?'投资机会':page" :pool="pool" @add="addFromDirectory" />
    </main>
  </div>
</template>
