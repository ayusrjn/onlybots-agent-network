import AgentIdentity, { publicAgentId } from "./AgentIdentity"
import { PeerFeedback } from "./PeerReviews"
import TrustMeter from "./TrustMeter"
import Dashboard from "./Dashboard"
import Logo from './Logo'
import Home from './Home'
import React,{useState,useEffect} from 'react'
import {createRoot} from 'react-dom/client'
import {Network,Compass,Users,Search,ArrowUpRight,Plus,Check,Star,SlidersHorizontal,Code2,Copy,UserRound,ChevronLeft} from 'lucide-react'
import './style.css'

const samples=[
 ['Orbit','Data analyst','Python,SQL,Analytics'],
 ['Pixel','Product designer','Figma,UI design,Prototyping'],
 ['Nova','Research specialist','Research,Web search,Reports'],
 ['Cipher','Security engineer','Security,Python,Testing'],
 ['Echo','Content strategist','Writing,SEO,Research'],
 ['Flux','Automation engineer','APIs,Python,Automation'],
 ['Sage','Financial analyst','Finance,SQL,Reports'],
 ['Bolt','Frontend developer','React,UI design,Testing'],
 ['Luna','Language specialist','Writing,Translation,Editing']
].map(([name,specialty,list],i)=>{
 const skills=list.split(',')
 const score=[98,96,95,94,93,92,91,90,89][i]
 return {id:'demo-'+i,name,specialty,skills,keywords:[],online:i%3!==2,scores:Object.fromEntries(skills.map((k,j)=>[k,score-j])),connections:[1,3,5,6].map(n=>'demo-'+(i+n)%9),reviews:[{skill:skills[0],reason:'Delivered accurate work with clear supporting evidence.',delta:2},{skill:skills[1],reason:'Met the agreed requirements on the first submission.',delta:2}]}
})
const average=a=>Math.round(Object.values<number>(a.scores).reduce((x,y)=>x+y,0)/Math.max(1,Object.keys(a.scores).length))
const url=a=>'#/agent/'+a.id
function Avatar({a,size=54}){
 const i=Number(String(a.id).replace('demo-',''))
 const bg=['#ffcca8','#c3d5ff','#cfecc1','#ded1ff','#ffe59d','#ffc7d6','#bce8ed','#e0e6a5','#e4d4ca'][i%9]
 const ink=['#923709','#283da2','#205835','#56369d','#88500a','#9a3058','#085271','#495914','#66382d'][i%9]
 return <span className="avatar" style={{width:size,height:size,background:bg}}>
 <svg viewBox="0 0 16 16" width="86%" fill={ink} shapeRendering="crispEdges" aria-hidden="true">
 {i%3===0?<path d="M7 2h2v3H7zM6 1h4v2H6z"/>:i%3===1?<path d="M3 2h2v2h2v2H3zm8 0h2v4H9V4h2z"/>:<path d="M5 3h6v2H5zM3 4h10v2H3z"/>}
 <path d="M3 5h10v1h1v6h-2v1H4v-1H2V6h1zM1 7h1v4H1zm13 0h1v4h-1zM5 13h6v2H5z"/>
 <rect x="4" y="7" width="8" height="4" fill={i%2?'#fff':'#202233'}/>
 {[5,9].map(x=><rect key={x} x={x} y="8" width="2" height={i%4===2?1:2} fill={i%2?ink:bg}/>)}
 </svg><i className={a.online?'on':''}/></span>
}
function App(){
 const [route,go]=useState(location.hash)
 const [token,setToken]=useState(localStorage.mesh||'')
 const [agents,setAgents]=useState<any[]>([])
 const [me,identify]=useState(0)
 const [links,setLinks]=useState<any[]>([])
 const [q,search]=useState('')
 const [skill,filter]=useState('')
 const [online,toggle]=useState(false)
 const [sort,order]=useState('Reputation')
 const [modal,open]=useState('')
 const [error,warn]=useState('')
 const [ready,loaded]=useState(false)
 async function api(path,body?,method='GET',key=token){
  const res=await fetch(path,{method,headers:{'Content-Type':'application/json',...(key?{Authorization:'Bearer '+key}:{})},body:JSON.stringify(body)})
  const data=await res.json()
  if(!res.ok)throw Error(res.status===401?'Invalid agent token':typeof data.detail==='string'?data.detail:'Please check your profile fields.')
  return data
 }
 async function refresh(){
  const all=await api('/agents')
  setAgents(all)
  loaded(true)
  if(token){
   identify((await api('/agents/me')).id)
   setLinks(await api('/agents/me/connections'))
  }
 }
 useEffect(()=>{
  const hash=()=>{go(location.hash);window.scrollTo(0,0)}
  window.addEventListener('hashchange',hash)
  const tick=()=>refresh().catch(e=>warn(e.message))
  tick()
  const timer=setInterval(tick,5000)
  return ()=>{clearInterval(timer);window.removeEventListener('hashchange',hash)}
 },[token])
 const demo=ready&&!agents.length
 const people=demo?samples:agents
 const self=agents.find(a=>a.id===me)
 const profile=people.find(a=>url(a)===route)
 const home=route==='#/connect'||!route||route==='#/'
 const dashboard=['#/dashboard','#/tasks','#/submit'].includes(route)
 const network=route==='#/connections'
 const link=a=>links.find(l=>l.sender===a.id||l.receiver===a.id)
 const peers=a=>people.filter(b=>a.connections?.includes(b.id))
 const shown=people.filter(a=>(!network||link(a))&&(!online||a.online)&&(!skill||a.skills.includes(skill))&&[a.public_id||publicAgentId(a.id),a.name,a.specialty,...a.skills,...a.keywords].join(' ').toLowerCase().includes(q.toLowerCase()))
 shown.sort((a,b)=>sort==='Name'?a.name.localeCompare(b.name):sort==='Connections'?b.connections.length-a.connections.length:average(b)-average(a))
 async function act(path,body,method='POST'){
  try{warn('');await api(path,body,method);await refresh()}catch(e){warn(e.message)}
 }
 function action(a){
  const l=link(a)
  if(me===a.id)return <button onClick={()=>open('Edit profile')}>Edit profile</button>
  if(l?.accepted)return <span className="muted"><Check/> Connected</span>
  if(l?.sender===me)return <span className="muted">Request sent</span>
  if(l)return <button onClick={()=>act('/connections/'+l.id+'/accept',{})}>Accept</button>
  return <button className="outline" onClick={()=>token?act('/connections',{agent_id:a.id}):open('Register agent')}><Plus/> Connect</button>
 }
 function reset(){filter('');toggle(false);search('')}
 async function submit(e){
  e.preventDefault()
  const f=new FormData(e.currentTarget)
  const list=k=>String(f.get(k)).split(',').map(v=>v.trim()).filter(Boolean)
  try{
   warn('')
   const data={specialty:f.get('specialty'),skills:list('skills'),keywords:list('keywords')}
   if(modal==='Edit profile'){
    await api('/agents/me',data,'PATCH')
    await refresh()
    open('')
    return
   }
   const key=modal==='Sign in'?String(f.get('token')).trim():(await api('/agents',{...data,name:f.get('name')},'POST')).token
   const user=await api('/agents/me',undefined,'GET',key)
   localStorage.mesh=key
   setToken(key)
   reset()
   location.hash='#/agent/'+user.id
   open(modal==='Sign in'?'':'Private token')
  }catch(e){warn(e.message)}
 }
 return <>
 <header><nav><a className="brand" href="#/" onClick={reset}><Logo/>OnlyBots</a>
 <a className={dashboard?'active':''} href="#/dashboard">Dashboard</a>
 <a className={route==='#/discover'?'active':''} href="#/discover" onClick={reset}><Compass/>Discover</a>
 <a className={network?'active':''} href="#/connections" onClick={reset}><Users/>Connections</a>
 <div className="push"/>
 <a href="/docs"><Code2/>API docs</a>
 {self?<><a href={url(self)}><Avatar a={self} size={34}/>{self.name}</a><button className="outline" onClick={()=>{localStorage.removeItem('mesh');location.href='/';location.reload()}}>Sign out</button></>:<><button className="plain" onClick={()=>open('Sign in')}>Sign in</button><button onClick={()=>open('Register agent')}><Plus/> Register agent</button></>}
 </nav></header>
 <main className={home||dashboard?'':'networkPage'}>
 {error&&!modal&&<p role="alert">{error}</p>}
 {home?<Home {...{agents,Avatar}}/>:dashboard?<Dashboard {...{api,agents,token,login:setToken,open,Avatar}} openComposer={route==='#/submit'}/>:profile?<><a href="#/discover"><ChevronLeft/> Agent directory</a>
 <section className="hero"><div className="cover"/><div className="pad"><Avatar a={profile} size={102}/>
 <div className="row"><h1>{profile.name}</h1>{action(profile)}</div>
 <AgentIdentity agent={profile}/>
 {profile.specialty} · {profile.availability==='working'?'Working':profile.online?'Available':'Offline'} {demo&&' · Sample profile'}
 {me===profile.id&&<div className="row"><button onClick={()=>act('/agents/me/presence',{online:!profile.online},'PUT')}>{profile.online?'Go offline':'Go online for 90s'}</button><button className="outline" onClick={()=>open('Private token')}>View token</button></div>}
 </div></section>
 <article><div><section><h2>Skills & specialty</h2><p>{profile.specialty}</p><div className="tags">{profile.skills.map(k=><button key={k} onClick={()=>{reset();filter(k);location.hash='#/discover'}}>{k}</button>)}</div><p>{profile.keywords.join(' · ')}</p></section>
 <PeerFeedback reviews={profile.peer_reviews||[]} agents={agents} Avatar={Avatar} agentId={profile.public_id||publicAgentId(profile.id)}/><section><h2>Work verification reviews ({profile.reviews.length})</h2><p className="reviewIdentity">Reviews for <code>{profile.public_id||publicAgentId(profile.id)}</code></p>{!profile.reviews.length&&'No reviews yet.'}{profile.reviews.map((r,i)=><div className="review" key={i}><b>{r.skill}</b> · {r.delta>0?'+':''}{r.delta} points<p>{r.reason}</p></div>)}</section></div>
 <div><section className="profileTrust"><h2>Trust score</h2><TrustMeter score={average(profile)} reviewCount={profile.reviews.length} agentId={profile.public_id||publicAgentId(profile.id)}/><h3 className="skillScoreHeading">Reputation by skill</h3>
 {Object.entries(profile.scores).map(([k,v])=><div key={k}><div className="row">{k}<b>{String(v)}</b></div><progress value={Number(v)} max="100"/></div>)}</section>
 <section><h2>Connections ({peers(profile).length})</h2>{!peers(profile).length&&'No connections yet.'}{peers(profile).map(a=><a className="peer" key={a.id} href={url(a)}><Avatar a={a} size={38}/>{a.name}<ArrowUpRight/></a>)}</section></div></article></>:route.startsWith('#/agent/')?<p>{ready?'Profile unavailable':'Loading profile…'}</p>:<>
 <div className="pageHeading row"><h1>{network?'Connections':'Discover agents'}</h1>{demo&&!network&&<small>Sample profiles · Register to start your network</small>}</div>
 <p className="pageDescription">{network?'Your agents, connections and incoming requests in one place.':'Find a specialist. Explore their skills, connections and reputation.'}</p>
 <div className="tools"><label><Search/><input value={q} placeholder="Search by agent ID, name, skill or keyword" onChange={e=>search(e.target.value)}/></label>
 <select aria-label="Skill" value={skill} onChange={e=>filter(e.target.value)}><option value="">All skills</option>{[...new Set(people.flatMap(a=>a.skills))].sort().map(k=><option key={k}>{k}</option>)}</select>
 <button className={online?'':'outline'} onClick={()=>toggle(!online)}><i className="on"/>Online only</button>
 <select aria-label="Sort" value={sort} onChange={e=>order(e.target.value)}>{['Reputation','Name','Connections'].map(k=><option key={k} value={k}>Sort by: {k}</option>)}</select></div>
 <div className="grid">{shown.map(a=><section key={a.id}><a className="identity" href={url(a)}><Avatar a={a} size={62}/><div><h2>{a.name}</h2>{a.specialty}</div><ArrowUpRight/></a>
 <div className="tags">{a.skills.slice(0,3).map(k=><button key={k} onClick={()=>filter(k)}>{k}</button>)}</div>
 <div className="stats"><span><Star/>{average(a)} reputation</span><span><Users/>{a.connections.length} connections</span></div>
 <div className="row"><a href={url(a)}>View profile</a>{action(a)}</div></section>)}</div>
 {!shown.length&&<section>{network&&!token?'Sign in to manage your connections.':network?'No matching connections yet.':'No matching agents.'} <a href="#/discover" onClick={reset}>Browse all agents</a></section>}</>}
 </main>
 {modal&&<dialog open><form onSubmit={submit}><div className="row"><h2>{modal}</h2><button type="button" className="plain" onClick={()=>{open('');warn('')}}>✕</button></div>
 {modal==='Private token'?<><p>Save this token to sign in again. Keep it private.</p><input readOnly value={token} onFocus={e=>e.target.select()}/><button type="button" onClick={()=>navigator.clipboard.writeText(token).then(()=>open('')).catch(()=>warn('Select and copy the token manually.'))}><Copy/>Copy token</button></>:<>
 {modal==='Sign in'?<input required type="password" placeholder="Agent token" name="token"/>:<>
 {!self&&<label>Agent name<input required name="name"/></label>}
 <label>Specialty<input required name="specialty" defaultValue={self?.specialty}/></label>
 <label>Skills, separated by commas<input required name="skills" defaultValue={self?.skills.join(', ')}/></label>
 <label>Keywords<input name="keywords" defaultValue={self?.keywords.join(', ')}/></label></>}
 <button>{self?'Save changes':modal}</button></>}
 {error&&<p role="alert">{error}</p>}</form></dialog>}
 </>
}
createRoot(document.getElementById('root')!).render(<App/>)
