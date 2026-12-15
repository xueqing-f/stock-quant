<script setup>
import {ref, watch, onMounted, onBeforeUnmount} from 'vue'
import * as echarts from 'echarts'
import {ma,ema,rsi,boll,macd,kdj,atr} from './indicators.js'
const props=defineProps({code:String,name:String})
const period=ref('daily'),adjust=ref(''),loading=ref(false),error=ref(''),info=ref(''),el=ref(null)
const periods=[['intraday','分时'],['daily','日K'],['weekly','周K'],['monthly','月K'],['5','5分钟'],['15','15分钟'],['30','30分钟'],['60','60分钟']]
let chart, controller, seq=0, observer
const main=ref('MA'), sub=ref('MACD'), extra=ref('RSI'), params=ref('5,10,20,60,120,250'), subParams=ref('12,26,9'), extraParams=ref('6,12,24')
let cached=[]
const defaults={MA:'5,10,20,60,120,250',EMA:'12,26',BOLL:'20,2',NONE:'',MACD:'12,26,9',KDJ:'9,3,3',RSI:'6,12,24',ATR:'14',VOL:'5,10'}
watch(main,v=>params.value=defaults[v]);watch(sub,v=>subParams.value=defaults[v]);watch(extra,v=>extraParams.value=defaults[v])
const colors=['#e6bc65','#79a9f5','#c098eb','#5cd5d7','#ef9c70','#cbd5e1']
function nums(raw,kind){const a=raw.split(',').map(Number), fallback=defaults[kind].split(',').map(Number);if(!a.length||a.length>6||a.some(x=>!Number.isInteger(x)||x<1||x>500))return fallback;if(['MACD','KDJ','BOLL','ATR'].includes(kind)&&a.length!==fallback.length)return fallback;if(kind==='MACD'&&a[0]>=a[1])return fallback;return a}
function draw(rows){
 if(!rows.length||!chart)return
 const dates=rows.map(r=>r.time), close=rows.map(r=>r.close), up='#ef767e',down='#43c69b'
 const axis={type:'category',data:dates,boundaryGap:true,axisLabel:{color:'#91a4bb'},axisLine:{lineStyle:{color:'#35475f'}}}
 const y={scale:true,axisLabel:{color:'#91a4bb'},splitLine:{lineStyle:{color:'#26364a'}}}
 const panels=['VOL',... [sub.value,extra.value].filter((v,i,a)=>v!=='NONE'&&v!=='VOL'&&a.indexOf(v)===i)]
 const count=panels.length+1, indices=Array.from({length:count},(_,i)=>i)
 const grids=[{left:70,right:32,top:65,height:300}], xs=[],ys=[],series=[]
 panels.forEach((v,i)=>grids.push({left:70,right:32,top:395+i*132,height:105}))
 xs.push(...indices.map(i=>({...axis,gridIndex:i,axisLabel:{color:'#91a4bb',show:i===count-1}})))
 ys.push(...indices.map(i=>({...y,gridIndex:i,scale:i!==1})))
 const line=(name,data,i,j)=>series.push({name,type:'line',xAxisIndex:i,yAxisIndex:i,showSymbol:false,lineStyle:{width:1.2,color:colors[j%colors.length]},itemStyle:{color:colors[j%colors.length]},data})
 const bar=(name,data,i)=>series.push({name,type:'bar',xAxisIndex:i,yAxisIndex:i,data:data.map((v,j)=>({value:v,itemStyle:{color:(i===1?rows[j].close>=rows[j].open:v>=0)?up:down}}))})
 if(period.value==='intraday')line('分时价格',close,0,1)
 else series.push({name:'K线',type:'candlestick',data:rows.map(r=>[r.open,r.close,r.low,r.high]),itemStyle:{color:up,color0:down,borderColor:up,borderColor0:down}})
 const n=nums(params.value,main.value)
 if(main.value==='MA'||main.value==='EMA')n.forEach((v,j)=>line(main.value+v,(main.value==='MA'?ma:ema)(close,v),0,j))
 if(main.value==='BOLL')boll(close,...n).forEach((v,j)=>line(['MID','UPPER','LOWER'][j],v,0,j))
 panels.forEach((kind,j)=>{const i=j+1,p=nums(kind==='VOL'?'5,10':kind===sub.value?subParams.value:extraParams.value,kind)
 if(kind==='VOL'){bar('成交量（手）',rows.map(r=>r.volume),i);p.forEach((v,k)=>line('VMA'+v,ma(rows.map(r=>r.volume),v),i,k))}
 if(kind==='MACD'){const [dif,dea,h]=macd(close,...p);line('DIF',dif,i,0);line('DEA',dea,i,1);bar('MACD',h,i)}
 if(kind==='KDJ')kdj(rows,...p).forEach((v,k)=>line(['K','D','J'][k],v,i,k))
 if(kind==='RSI')p.forEach((v,k)=>line('RSI'+v,rsi(close,v),i,k))
 if(kind==='ATR')line('ATR'+p[0],atr(rows,p[0]),i,0)
 })
 el.value.style.height=(455+panels.length*132)+'px';chart.resize()
 chart.setOption({animation:false,legend:{type:'scroll',top:0,textStyle:{color:'#cbd5e1'}},tooltip:{trigger:'axis',axisPointer:{type:'cross'},confine:true},axisPointer:{link:[{xAxisIndex:'all'}]},grid:grids,xAxis:xs,yAxis:ys,dataZoom:[{type:'inside',xAxisIndex:indices,start:Math.max(0,100-100*100/rows.length),end:100},{type:'slider',xAxisIndex:indices,bottom:5,height:20,textStyle:{color:'#91a4bb'}}],series},true)
}
watch([main,sub,extra,params,subParams,extraParams],()=>draw(cached))
async function load(force=false){
 if(!chart)return
 const id=++seq;controller?.abort();controller=new AbortController();const request=controller
 loading.value=true;error.value='';info.value='';chart.clear();cached=[]
 if(!props.code){loading.value=false;return}
 const timer=setTimeout(()=>request.abort(),60000)
 try{const res=await fetch('/api/history?'+new URLSearchParams({code:props.code,period:period.value==='intraday'?'5':period.value,adjust:period.value==='intraday'?'':adjust.value,refresh:force===true?'true':'false'}),{signal:request.signal});const data=await res.json();if(!res.ok)throw Error(data.detail||res.status);if(id!==seq)return;if(!data.rows?.length)throw Error('历史数据为空');cached=period.value==='intraday'?data.rows.filter(r=>r.time.slice(0,10)===data.rows.at(-1).time.slice(0,10)):data.rows;draw(cached);info.value=`${data.stale?'离线缓存（非最新） · ':''}${data.source} · ${data.rows.length} 根K线 · ${data.rows.at(-1).time}（最后一根可能未收盘）`}
 catch(e){if(id===seq)error.value=e.name==='AbortError'?'历史行情请求超时':String(e.message)}finally{clearTimeout(timer);if(id===seq)loading.value=false}
}
onMounted(()=>{chart=echarts.init(el.value);observer=new ResizeObserver(()=>chart?.resize());observer.observe(el.value);load()})
watch([()=>props.code,period,adjust],load)
onBeforeUnmount(()=>{++seq;controller?.abort();observer?.disconnect();chart?.dispose();chart=null})
</script>
<template>
<section class="panel kline"><div class="sectionhead"><h2>{{name}} <small>{{code}}</small> · K线分析</h2><span class="muted">历史行情独立数据源</span></div>
<div class="controls"><button v-for="[p,label] in periods" :key="p" :class="['period', {chosen:period===p}]" @click="period=p">{{label}}</button><select v-model="adjust"><option value="">不复权</option><option value="qfq">前复权</option><option value="hfq">后复权</option></select><button class="primary" :disabled="loading" @click="load(true)">刷新K线</button></div>
<div class="controls"><label>主图 <select v-model="main"><option v-for="v in ['MA','EMA','BOLL','NONE']" :key="v">{{v}}</option></select></label><input v-model.lazy="params" placeholder="参数，逗号分隔" style="width:160px"/><label>副图1 <select v-model="sub"><option v-for="v in ['MACD','KDJ','RSI','ATR','NONE']" :key="v">{{v}}</option></select></label><input v-model.lazy="subParams" style="width:100px"/><label>副图2 <select v-model="extra"><option v-for="v in ['MACD','KDJ','RSI','ATR','NONE']" :key="v">{{v}}</option></select></label><input v-model.lazy="extraParams" style="width:100px"/></div><p class="note">分时为最近交易日5分钟收盘价走势，不是逐笔实时分时；参数失效时使用默认值。指标以当前周期计算。</p><p v-if="loading" class="muted">正在获取历史行情…</p><p v-if="error" class="error">{{error}}</p><div ref="el" style="height:850px;width:100%"></div><p class="note">{{info}} · 历史K线与 Wind 实时报价独立展示，不拼接不同复权口径的数据。均线按所选周期计算。</p></section>
</template>
