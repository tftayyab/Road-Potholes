import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  Activity, AlertTriangle, ArrowDownToLine, ArrowLeft, ArrowRight, BarChart3, Bike, Bot, CheckCircle2,
  ChevronDown, ChevronRight, CircleHelp, ClipboardCheck, Clock3, CloudDownload, CloudSun, Database, Info,
  FileImage, FileText, Gauge, GitBranch, HardHat, Home, Layers3, LocateFixed, LogOut, Map,
  MapPin, Menu, Navigation, Plus, RefreshCw, Route, Search, Settings, Shield, SlidersHorizontal,
  Smartphone, Sparkles, Trash2, Upload, Users, Wrench, X, Zap
} from 'lucide-react';
import { MapContainer, TileLayer, Circle, CircleMarker, Polyline, Popup, GeoJSON as LeafletGeoJSON, useMap, useMapEvents } from 'react-leaflet';
import * as Leaflet from 'leaflet';
import 'leaflet/dist/leaflet.css';
import './style.css';

const API_BASE_RAW = import.meta.env.VITE_API_BASE ?? (import.meta.env.DEV ? 'http://localhost:8000' : '');
// Accept either an origin or an origin already ending in /api. Never create /api/api.
const API_ORIGIN = API_BASE_RAW.replace(/\/api\/?$/, '').replace(/\/+$/, '');
const API = API_ORIGIN + '/api';
const getToken = () => localStorage.getItem('sri_token') || '';
const assetUrl = path => {
  if (!path) return path;
  if (path.startsWith('/api/demo-evidence/')) return API_ORIGIN + path.replace(/^\/api/, '');
  if (path.startsWith('/demo-evidence/')) return API_ORIGIN + path;
  return path;
};
async function submitReportJob(path, body, onProgress) {
  const started = await api(path, { method: 'POST', body: body === undefined ? undefined : JSON.stringify(body) });
  if (!started?.job_id) throw new Error('The report service did not return a job ID.');
  const deadline = Date.now() + 12 * 60 * 1000;
  while (Date.now() < deadline) {
    await new Promise(resolve => setTimeout(resolve, 1500));
    const job = await api(`/llm/jobs/${encodeURIComponent(started.job_id)}`);
    onProgress?.(job.progress || 'Preparing your report…');
    if (job.status === 'completed') return job.result;
    if (job.status === 'failed') throw new Error(job.error || 'The report worker failed. Check the backend log.');
  }
  throw new Error('The report is taking longer than 12 minutes. Check /content/sri-backend.log before retrying.');
}
const escapeHtml = value => String(value ?? '').replace(/[&<>\"']/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','\"':'&quot;',"'":'&#39;'}[ch]));
async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (getToken()) headers.Authorization = `Bearer ${getToken()}`;
  if (options.body && !(options.body instanceof FormData)) headers['Content-Type'] = 'application/json';
  const response = await fetch(API + path, { ...options, headers });
  const contentType = response.headers.get('content-type') || '';
  const data = contentType.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) throw new Error(data?.detail || data?.message || response.statusText || 'Request failed');
  return data;
}
const money = n => new Intl.NumberFormat('en-PK', { maximumFractionDigits: 0 }).format(Number(n || 0));
const date = x => x ? new Date(x).toLocaleString() : 'Not recorded';
const statusColor = s => ({ Good:'#14b88a', Fair:'#e5aa38', Poor:'#f08b43', Critical:'#df5b61', 'Insufficient data':'#8393a5' }[s] || '#8393a5');
const severityLabel = n => ({1:'Low',2:'Moderate',3:'High',4:'Severe',5:'Extreme'}[n] || 'Unknown');
function appendGeoJSONPoints(value, target, limit=2500) {
  if (target.length >= limit || value == null) return;
  if (Array.isArray(value)) {
    if (value.length >= 2 && typeof value[0] === 'number' && typeof value[1] === 'number') target.push([value[1], value[0]]);
    else for (const child of value) { if (target.length >= limit) break; appendGeoJSONPoints(child, target, limit); }
  }
}

function Login({ onLogin }) {
  const [mode,setMode]=useState('login');
  const [email,setEmail]=useState('admin@smartroad.local');
  const [password,setPassword]=useState('');
  const [fullName,setFullName]=useState('');
  const [busy,setBusy]=useState(false); const [error,setError]=useState('');
  async function submit(e) {
    e.preventDefault(); setBusy(true); setError('');
    try {
      if(mode==='register') {
        await api('/auth/register',{method:'POST',body:JSON.stringify({email,password,full_name:fullName})});
      }
      const res=await api('/auth/login',{method:'POST',body:JSON.stringify({email,password})});
      localStorage.setItem('sri_token',res.access_token); onLogin(res.user);
    } catch(e) { setError(e.message); } finally { setBusy(false); }
  }
  return <div className="login-wrap"><div className="login-art"><div className="brand-large"><div className="brand-mark"><Activity size={25}/></div><div><b>ROAD<span>INTEL</span></b><small>SMART ROAD INTELLIGENCE • PAKISTAN</small></div></div><div className="login-copy"><div className="eyebrow">KARACHI INFRASTRUCTURE INTELLIGENCE</div><h1>Better roads begin<br/>with better <em>data.</em></h1><p>One connected workspace for road condition monitoring, inspection planning and maintenance decisions.</p><div className="login-points"><span><MapPin size={15}/> Geospatial road insights</span><span><Route size={15}/> Intelligent inspection routes</span><span><Shield size={15}/> Verified operational records</span></div></div><div className="login-foot">OPEN-SOURCE FOUNDATION <i/> DESIGNED FOR CIVIC INFRASTRUCTURE</div></div><form className="login-card" onSubmit={submit}><div className="eyebrow">{mode==='login'?'SECURE ACCESS':'CITIZEN ACCOUNT'}</div><h2>{mode==='login'?'Welcome back':'Create an account'}</h2><p>{mode==='login'?'Sign in to your road intelligence workspace.':'Create a citizen account to submit reports and track their status.'}</p>{error && <div className="error-box">{error}</div>}{mode==='register'&&<label>Full name<input value={fullName} onChange={e=>setFullName(e.target.value)} minLength="2" maxLength="120" required/></label>}<label>Email address<input value={email} onChange={e=>setEmail(e.target.value)} type="email" required/></label><label>Password<input value={password} onChange={e=>setPassword(e.target.value)} type="password" minLength={mode==='register'?10:1} required/></label><button className="btn primary wide" disabled={busy}>{busy?(mode==='login'?'Signing in…':'Creating account…'):(mode==='login'?'Sign in':'Create citizen account')} <ArrowRight size={16}/></button><button type="button" className="text-btn login-switch" onClick={()=>{setMode(mode==='login'?'register':'login');setError('')}}>{mode==='login'?"Need to submit a citizen report? Create an account":"Already registered? Sign in"}</button>{mode==='login'&&<div className="demo-login"><b>DEMO ADMIN ACCOUNT</b><span>Email: admin@smartroad.local</span><span>Local default password: RoadIntel@123</span><small>Google Colab uses the password entered in the launcher instead. It replaces the local default on each launch.</small></div>}</form></div>
}

function StatCard({ label, value, note, icon:Icon, tone='mint', suffix='' }) {
  return <div className="stat-card"><div className={`stat-icon ${tone}`}><Icon size={18}/></div><div className="stat-main"><div className="stat-label">{label}</div><div className="stat-value">{value ?? '—'}<small>{suffix}</small></div><div className="stat-note">{note}</div></div></div>;
}
function SectionTitle({ eyebrow, title, subtitle, action }) { return <div className="section-title"><div><div className="eyebrow">{eyebrow}</div><h2>{title}</h2>{subtitle && <p>{subtitle}</p>}</div>{action}</div>; }
function Badge({ children, tone='muted' }) { return <span className={`badge ${tone}`}>{children}</span>; }
function Empty({ title='Nothing here yet', text='Records will appear when data is added.' }) { return <div className="empty"><div className="empty-icon"><Database size={20}/></div><b>{title}</b><span>{text}</span></div>; }
function Table({ columns, rows, emptyText='No records found.' }) { return <div className="table-scroll"><table><thead><tr>{columns.map(c=><th key={c.key}>{c.label}</th>)}</tr></thead><tbody>{rows.length ? rows.map((row,i)=><tr key={row.id ?? i}>{columns.map(c=><td key={c.key}>{c.render ? c.render(row) : row[c.key] ?? '—'}</td>)}</tr>) : <tr><td colSpan={columns.length}><Empty text={emptyText}/></td></tr>}</tbody></table></div>; }

function MapAutoFit({ points }) {
  const map = useMap();
  const signature = points.map(point => `${point[0].toFixed(5)},${point[1].toFixed(5)}`).join('|');
  useEffect(() => {
    if (!points.length) return;
    if (points.length === 1) map.setView(points[0], 14);
    else map.fitBounds(Leaflet.latLngBounds(points), { padding: [42, 42], maxZoom: 14 });
  }, [map, signature]);
  return null;
}

function MapCenterOnChange({ center }) {
  const map = useMap();
  useEffect(() => { if (center?.[0] != null && center?.[1] != null) map.flyTo(center, Math.max(14, map.getZoom()), { duration: .35 }); }, [map, center?.[0], center?.[1]]);
  return null;
}

function MapFocusEffect({ focusTarget }) {
  const map = useMap();
  const focusData = focusTarget?.data || {};
  useEffect(() => {
    const latitude = Number(focusData.latitude);
    const longitude = Number(focusData.longitude);
    if (Number.isFinite(latitude) && Number.isFinite(longitude)) {
      map.flyTo([latitude, longitude], 16, { duration: 0.75 });
    }
  }, [map, focusTarget?.nonce, focusTarget?.kind, focusData.id, focusData.latitude, focusData.longitude]);
  return null;
}


function CitizenLocationPicker({graph, latitude, longitude, onPick, purpose='report'}) {
  const nodes = graph?.nodes || [];
  const nodeById = useMemo(() => Object.fromEntries(nodes.map(n => [n.id, n])), [nodes]);
  const lat = Number(latitude);
  const lon = Number(longitude);
  const centre = [Number.isFinite(lat) ? lat : 24.8615, Number.isFinite(lon) ? lon : 67.0099];
  return <div className="citizen-location-picker">
    <div className="citizen-map-instruction"><MapPin size={16}/><div><b>{purpose==='photo'?'Pin where this photo was taken':'Choose the exact place on the map'}</b><span>{purpose==='photo'?'Click or tap the road location shown in the photo. This location is saved with the photo evidence and the citizen report.':'Click or tap the map where the road issue is located. The pin and coordinates will update automatically.'}</span></div></div>
    <MapContainer center={centre} zoom={14} scrollWheelZoom className="leaflet-map" preferCanvas>
      <MapCenterOnChange center={centre}/>
      <MapClickPicker onPick={onPick}/>
      <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"/>
      {(graph?.edges||[]).map((edge,index)=>{const a=nodeById[edge.from],b=nodeById[edge.to];if(!a||!b)return null;return <Polyline key={edge.road_id||index} positions={edge.geometry?.length?edge.geometry:[[a.latitude,a.longitude],[b.latitude,b.longitude]]} pathOptions={{color:'#8aa6a4',weight:2.5,opacity:.5}}/>})}
      <CircleMarker center={centre} radius={9} pathOptions={{color:'#fff',weight:3,fillColor:'#0e9b82',fillOpacity:1}}>
        <Popup><b>Selected report location</b><br/>{centre[0].toFixed(6)}, {centre[1].toFixed(6)}</Popup>
      </CircleMarker>
    </MapContainer>
    <div className="citizen-map-coordinates"><span><b>Selected coordinates</b><small>Latitude {centre[0].toFixed(6)} · Longitude {centre[1].toFixed(6)}</small></span><Badge tone="success">Pin selected</Badge></div>
  </div>;
}

function MapClickPicker({ onPick }) {
  useMapEvents({ click(event) { onPick(event.latlng.lat, event.latlng.lng); } });
  return null;
}

function IgnoreMapPicker({ graph, rules=[], latitude, longitude, radius, onPick }) {
  const nodes = graph?.nodes || [];
  const nodeById = useMemo(() => Object.fromEntries(nodes.map(n => [n.id, n])), [nodes]);
  const centre = [Number(latitude)||24.89, Number(longitude)||67.075];
  return <div className="ignore-map-picker"><div className="ignore-map-instruction"><MapPin size={15}/> Click the map to choose the exact point for this rule. The pin will move to your selection.</div>
    <MapContainer center={centre} zoom={13} scrollWheelZoom className="leaflet-map" preferCanvas>
      <MapCenterOnChange center={centre}/>
      <MapClickPicker onPick={onPick}/>
      <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"/>
      {(graph?.edges||[]).map((edge,index)=>{const a=nodeById[edge.from],b=nodeById[edge.to];if(!a||!b)return null;return <Polyline key={edge.road_id||index} positions={edge.geometry?.length?edge.geometry:[[a.latitude,a.longitude],[b.latitude,b.longitude]]} pathOptions={{color:'#8aa6a4',weight:3,opacity:.55}}/>})}
      {rules.filter(r=>r.active).map(rule=><Circle key={rule.id} center={[rule.latitude,rule.longitude]} radius={rule.radius_m} pathOptions={{color:'#d89d3c',fillColor:'#f5c66b',fillOpacity:.08,weight:1.5,dashArray:'5 5'}}/>)}
      <Circle center={centre} radius={Math.max(1,Number(radius)||30)} pathOptions={{color:'#df5b61',fillColor:'#df5b61',fillOpacity:.12,weight:2}}/>
      <CircleMarker center={centre} radius={8} pathOptions={{color:'#fff',weight:3,fillColor:'#df5b61',fillOpacity:1}}><Popup><b>New ignore-rule location</b><br/>{centre[0].toFixed(6)}, {centre[1].toFixed(6)}</Popup></CircleMarker>
    </MapContainer>
    <div className="ignore-map-coordinates"><b>{centre[0].toFixed(6)}, {centre[1].toFixed(6)}</b><span>Selected location • {Math.max(1,Number(radius)||30)} m radius</span></div>
  </div>;
}

function FitMap({ graph, roads, defects, citizenReports=[], sensorEvents=[], routeResult, selectedRoad, onRoadSelect, layers, onDefectSelect, onCitizenSelect, onSensorSelect, infrastructureLayers=[], onInfrastructureSelect, focusTarget=null, roadFilter='All', defectStatusFilter='All', defectTypeFilter='All', mapSearchTerm='', utilityVisibility={} }) {
  const searchLower = mapSearchTerm.toLowerCase();
  const nodes = graph?.nodes || [];
  const visibleNodes = searchLower ? nodes.filter(n=>String(n.id).toLowerCase().includes(searchLower)) : nodes;
  const nodeById = useMemo(()=>Object.fromEntries(nodes.map(n=>[n.id,n])),[nodes]);
  const roadsByPair = useMemo(()=>Object.fromEntries((roads||[]).map(r=>[[r.from_node,r.to_node].sort().join('|'),r])),[roads]);
  const routePairs = useMemo(()=>new Set((routeResult?.path||[]).slice(1).map((n,i)=>[routeResult.path[i],n].sort().join('|'))),[routeResult]);
  const roadSegments = (graph?.edges || []).filter(e=>{if(!searchLower)return true;const road=roadsByPair[[e.from,e.to].sort().join('|')];return `${road?.name||''} ${e.from} ${e.to}`.toLowerCase().includes(searchLower)});
  const showJunctionMarkers = layers.junctions && visibleNodes.length <= 250;
  const fitPoints = [...nodes.map(n=>[Number(n.latitude),Number(n.longitude)]), ...roads.map(r=>[Number(r.latitude),Number(r.longitude)]), ...defects.map(d=>[Number(d.latitude),Number(d.longitude)]), ...citizenReports.map(r=>[Number(r.latitude),Number(r.longitude)]), ...sensorEvents.map(e=>[Number(e.latitude),Number(e.longitude)])].filter(p=>p.every(Number.isFinite));
  for (const layer of infrastructureLayers) {
    if (utilityVisibility[layer.id] === false) continue;
    if (fitPoints.length >= 4500) break;
    appendGeoJSONPoints(layer.geojson?.features?.map(feature=>feature.geometry?.coordinates), fitPoints, 4500);
  }
  return <div className="map-frame"><MapContainer center={[24.89,67.075]} zoom={11} scrollWheelZoom className="leaflet-map" preferCanvas>
    <MapAutoFit points={fitPoints}/><MapFocusEffect focusTarget={focusTarget}/>
    <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"/>
    {layers.roads && roadSegments.map((e,i)=>{
      const a=nodeById[e.from],b=nodeById[e.to]; if(!a||!b)return null;
      const road=roadsByPair[[e.from,e.to].sort().join('|')];
      if(roadFilter!=='All' && road && road.status!==roadFilter)return null;
      if(roadFilter!=='All' && !road && roadFilter!=='Insufficient data')return null;
      const color=road?statusColor(road.status):(e.source==='OpenStreetMap'?'#82929d':statusColor(e.condition>=80?'Good':e.condition>=60?'Fair':e.condition>=35?'Poor':'Critical'));
      const isSelected=selectedRoad && road?.id===selectedRoad.id;
      const isRoute=routePairs.has([e.from,e.to].sort().join('|'));
      return <Polyline key={e.road_id||i} positions={e.geometry?.length ? e.geometry : [[a.latitude,a.longitude],[b.latitude,b.longitude]]}
        pathOptions={{color:isRoute?'#12b98f':color,weight:isRoute?8:isSelected?7:5,opacity:isRoute?1:.86}}
        eventHandlers={{click:()=>road&&onRoadSelect?.({kind:'road',data:road})}}>
        <Popup><div className="map-popup"><b>{road?.name || `${e.from} – ${e.to}`}</b><p>{road?(road.condition_score==null?'No condition score: not enough survey evidence':`Condition score: ${Math.round(road.condition_score)}/100 (${road.status})`):`${Number(e.length_km||0).toFixed(2)} km mapped road link`}</p><small>{e.source==='OpenStreetMap'?'OpenStreetMap geometry, not a road-condition assessment':`Observations: ${road?.observation_count??0} • Confidence: ${Math.round((road?.confidence||0)*100)}%`}</small><small>Click this line to open its full explanation.</small></div></Popup>
      </Polyline>;
    })}
    {layers.defects && defects.filter(d=>(defectStatusFilter==='All'||d.status===defectStatusFilter)&&(defectTypeFilter==='All'||d.defect_type===defectTypeFilter)).map(d=><CircleMarker key={`d-${d.id}`} center={[d.latitude,d.longitude]} radius={8+Math.min(d.severity||2,4)} pathOptions={{color:'#fff',weight:2,fillColor:'#df5b61',fillOpacity:.96}}
      eventHandlers={{click:()=>onDefectSelect?.({kind:'defect',data:d})}}>
      <Popup><div className="map-popup"><b>{d.defect_type} report #{d.id}</b><p>Severity: {severityLabel(d.severity)} • Confidence: {Math.round((d.confidence||0)*100)}%</p><small>Status: {d.status} • Source: {d.source}</small>{d.simulated&&<small className="map-demo-label">SYNTHETIC DEMONSTRATION RECORD</small>}{d.image_url&&<img className="map-popup-photo" src={assetUrl(d.image_url)} alt="Synthetic demo road damage evidence"/>}<small>Red circle = reported defect location, not a confirmed severity boundary.</small></div></Popup>
    </CircleMarker>)}
    {layers.citizens!==false && citizenReports.map(report=><CircleMarker key={`citizen-${report.id}`} center={[report.latitude,report.longitude]} radius={7} pathOptions={{color:'#fff',weight:2,fillColor:'#2878c8',fillOpacity:.94}} eventHandlers={{click:()=>onCitizenSelect?.({kind:'citizen',data:report})}}><Popup><div className="map-popup"><b>Citizen report #{report.id}</b><p>{report.defect_type} • {report.status}</p><small>{report.is_simulated?'SYNTHETIC DEMONSTRATION REPORT':'Resident submission'}</small></div></Popup></CircleMarker>)}
    {layers.vibrations!==false && sensorEvents.filter(event=>event.latitude!=null&&event.longitude!=null).map(event=><CircleMarker key={`vibration-${event.id}`} center={[event.latitude,event.longitude]} radius={7} pathOptions={{color:'#fff',weight:2,fillColor:'#8b5cf6',fillOpacity:.95}} eventHandlers={{click:()=>onSensorSelect?.({kind:'sensor',data:event})}}><Popup><div className="map-popup"><b>Vibration event #{event.id}</b><p>{event.classification} • {Math.round((event.confidence||0)*100)}% confidence</p><small>{event.mode} • {event.simulated?'Synthetic demo':'Recorded'}</small></div></Popup></CircleMarker>)}
    {focusTarget?.data?.latitude!=null && <CircleMarker center={[Number(focusTarget.data.latitude),Number(focusTarget.data.longitude)]} radius={18} pathOptions={{color:'#f7b844',weight:4,fill:false,opacity:1}}/>}
    {layers.utilities && infrastructureLayers.filter(layer=>utilityVisibility[layer.id]!==false).map(layer=><LeafletGeoJSON key={`utility-${layer.id}`} data={layer.geojson}
      style={()=>({color:layer.color||'#2563eb',weight:5,opacity:.9,fillColor:layer.color||'#2563eb',fillOpacity:.16})}
      pointToLayer={(feature,latlng)=>Leaflet.circleMarker(latlng,{radius:6,color:'#fff',weight:2,fillColor:layer.color||'#2563eb',fillOpacity:.95})}
      onEachFeature={(feature,leafletLayer)=>{
        const props=feature?.properties||{}; const title=props.name||props.id||layer.name;
        leafletLayer.bindPopup(`<b>${escapeHtml(title)}</b><br/>${escapeHtml(layer.category)} utility layer<br/><small>${Object.keys(props).length} feature attributes</small>`);
        leafletLayer.on('click',()=>onInfrastructureSelect?.({kind:'utility',data:{layer,properties:props}}));
      }}/>) }
    {showJunctionMarkers && visibleNodes.map(n=><CircleMarker key={`node-${n.id}`} center={[n.latitude,n.longitude]} radius={4} pathOptions={{color:'#fff',weight:1,fillColor:'#263b50',fillOpacity:.9}}><Popup><b>Road junction</b><br/>{n.id}<br/><small>Graph node: a possible inspection route state.</small></Popup></CircleMarker>)}
  </MapContainer><div className="map-attribution-note"><span className="live-dot"/> {graph?.source==='OpenStreetMap'?'OpenStreetMap road network':'Demonstration road graph'} <i/> Map tiles © OpenStreetMap</div></div>;
}

function MapControls({layers,onChange,compact=false}) { return <div className={`map-toggles ${compact?'compact':''}`}>{[{key:'roads',label:'Road condition lines'},{key:'defects',label:'Defect reports'},{key:'citizens',label:'Citizen reports'},{key:'vibrations',label:'Vibration events'},{key:'junctions',label:'Junction dots'},{key:'utilities',label:'Utility overlays'}].map(l=><label key={l.key} title={`Show or hide ${l.label.toLowerCase()}`}><input type="checkbox" checked={!!layers[l.key]} onChange={e=>onChange({...layers,[l.key]:e.target.checked})}/>{l.label}</label>)}</div>; }

function HowToPage({onNavigate}) {
  const sections=[
    ['Overview','A quick health check of the project: mapped road records, critical assessed sections, defects awaiting review and average score. Starter values are synthetic until real surveys are uploaded.'],
    ['Inspection routes','Choose a start and destination. A* plans an efficient inspection route; UCS finds the lowest weighted cost; BFS explores the fewest connected road links; Greedy Best-First chooses a quick heuristic direction but is not guaranteed optimal.'],
    ['Road segments','Review condition scores, observation counts, confidence, survey date and source. A grey / Insufficient data segment is not a zero-quality road; it has not been assessed well enough.'],
    ['Defect register','Inspect reported or detected potholes, cracks, rough surfaces and manhole problems. A report is not confirmed until an authorised reviewer verifies it.'],
    ['Motorcycle fleet','Review devices and GPS-linked vibration data. The window test uses synthetic samples; use labelled, calibrated real sensor data before trusting a trained pothole classifier.'],
    ['Citizen reports','Review public submissions and attached evidence. Citizen-reported issues remain separate from verified defects. Synthetic demo examples are visibly marked.'],
    ['Repairs and maintenance','Record repair work and before/after scores. The maintenance outlook is a transparent rule-based inspection priority, not an AI prediction of road life.'],
    ['Survey coverage and analytics','Coverage measures how much of the network has enough survey evidence. Analytics and CSV exports help review records, source mix and priorities.'],
    ['Root-cause context','Shows rainfall, utility maps, traffic and repair information that may be relevant. Nearby rain or a pipeline does not prove the cause of a pothole.'],
    ['Image detection','YOLO can draw detection boxes when authorised trained weights are installed. Ollama vision can describe an image, but that is a separate capability and not a calibrated detector.'],
    ['AI Copilot','Uses Ollama to write a detailed plain-English report from database facts and weather context. When Ollama is offline, it shows a clearly labelled facts-only report—not a fake AI response.']
  ];
  return <div className="page-stack"><SectionTitle eyebrow="HELP & EXPLANATIONS" title="How to use RoadIntel" subtitle="A plain-language guide to the map, the main tools and what each result means." action={<button className="btn primary" onClick={()=>onNavigate('map')}><Map size={15}/> Open full-screen map</button>}/>
    <section className="panel"><div className="panel-head"><div><h3>Reading the full-screen map</h3><p>Open Live road map to see the explanation overlay on top of the map.</p></div><Badge tone="info">Map key</Badge></div>
      <div className="guide-legend-grid">
        {[['#14b88a','Green road line','Good recorded condition: score 80–100.'],['#e5aa38','Yellow road line','Fair recorded condition: score 60–79.'],['#f08b43','Orange road line','Poor recorded condition: score 35–59.'],['#df5b61','Red road line','Critical recorded condition: below 35.'],['#8393a5','Grey road line','Insufficient data; this is not a score of zero.'],['#df5b61','Red circle','Reported defect location. Size reflects reported severity, not real pothole dimensions.'],['#2878c8','Blue circle','Citizen report; it is not confirmed until an inspector verifies it.'],['#8b5cf6','Purple circle','GPS-linked vibration event from a motorcycle sensor.'],['#263b50','Dark dot','Road junction / graph node used in route-search algorithms.'],['#12b98f','Thick bright-green line','Calculated route, shown only when a route is active.']].map(([color,title,desc])=><div className="guide-legend-item" key={title}><i style={{background:color}}/><div><b>{title}</b><span>{desc}</span></div></div>)}
      </div>
      <div className="guide-callout"><Info size={16}/><span>Click any road, red circle or utility feature to open its details. Use separate dropdowns to filter road condition, defect review status and defect type. The checkboxes show or hide roads, defects, junctions and utility overlays.</span></div>
    </section>
    <section className="panel"><div className="panel-head"><div><h3>Main dashboard functions</h3><p>What each section does and how to interpret its results.</p></div></div><div className="guide-function-grid">{sections.map(([title,description])=><article className="guide-function-card" key={title}><b>{title}</b><p>{description}</p></article>)}</div></section>
    <section className="panel"><div className="panel-head"><div><h3>Add your own utility map</h3><p>Upload a map of water, gas, sewer, drainage, electricity or telecom infrastructure.</p></div><Layers3 size={20}/></div><ol className="guide-steps"><li>Open <b>Utility map layers</b> in the sidebar.</li><li>Enter a layer name, choose the network type and line colour.</li><li>Upload a <b>.geojson</b> or <b>.json</b> file in WGS84 / EPSG:4326 coordinates.</li><li>Click Add layer, then return to the full-screen map and turn the layer on or off.</li></ol><p className="muted-text">For a shapefile, use QGIS to reproject/export it as GeoJSON in EPSG:4326 first. Test files are included at <code>examples/utility-layers/</code>; they are synthetic demonstration lines, not real utility infrastructure.</p><button className="btn soft" onClick={()=>onNavigate('utility')}><Upload size={15}/> Open utility-layer uploader</button>
    </section>
    <div className="notice-bar warning"><AlertTriangle size={17}/><div><b>Important data rule:</b> A map line, a weather record, a vibration alert or a citizen report is evidence to review—not proof of a road defect or its cause. Synthetic records are for demonstration only. Verify field conditions before making maintenance decisions.</div></div>
  </div>;
}


function Overview({ data, graph, roads, defects, reports=[], sensorEvents=[], routeResult, onRoadSelect, selectedRoad, onDefectSelect, onCitizenSelect, layers, setLayers, refresh, runSimulation, onNavigate, user }) {
  const [search,setSearch]=useState(''); const [mapFilter,setMapFilter]=useState('All');
  const filteredRoads = useMemo(()=>roads.filter(r=>mapFilter==='All'||r.status===mapFilter),[roads,mapFilter]);
  return <div className="page-stack"><div className="hero-strip"><div><div className="eyebrow light">KARACHI • ROAD NETWORK INTELLIGENCE</div><h2>Infrastructure, in focus.</h2><p>Monitor network condition, review emerging defects and plan the next inspection.</p></div><div className="hero-actions"><button className="btn glass" onClick={refresh}><RefreshCw size={15}/> Refresh data</button>{['super_admin','official','inspector'].includes(user?.role)&&<button className="btn white" onClick={runSimulation}><Zap size={15}/> Simulate survey</button>}</div><div className="hero-orbit orbit-one"/><div className="hero-orbit orbit-two"/></div>
    <div className="stats-grid"><StatCard label="Road segments" value={data?.segments ?? '—'} note="Mapped network records" icon={GitBranch}/><StatCard label="Critical sections" value={data?.critical ?? '—'} note="Require urgent review" icon={AlertTriangle} tone="red"/><StatCard label="Defects to review" value={data?.open_defects ?? '—'} note="Awaiting verification" icon={ClipboardCheck} tone="amber"/><StatCard label="Average road score" value={data?.avg_condition ?? '—'} suffix="/100" note="Higher score is better" icon={Gauge} tone="blue"/></div>
    <div className="notice-bar"><AlertTriangle size={17}/><div><b>Demonstration dataset:</b> Starter records are simulated and must not be reported as verified Karachi road observations. Upload field data or import OpenStreetMap to move beyond the sample graph.</div>{['super_admin','official'].includes(user?.role)&&<button onClick={()=>onNavigate('system')}>Data sources <ChevronRight size={15}/></button>}</div>
    <section className="panel healthy-roads-panel"><div className="panel-head"><div><div className="eyebrow">POSITIVE CONDITION EXAMPLES</div><h3>Roads currently in good condition</h3><p>Green segments provide a useful comparison with the roads needing urgent review. These starter scores are simulated.</p></div><Badge tone="success">{roads.filter(r=>r.status==='Good').length} good segments</Badge></div><div className="healthy-road-list">{roads.filter(r=>r.status==='Good').sort((a,b)=>(b.condition_score||0)-(a.condition_score||0)).slice(0,5).map(road=><div className="healthy-road-item" key={road.id}><span className="healthy-road-dot"/><div><b>{road.name}</b><small>{road.length_km.toFixed(1)} km • {road.observation_count} observations</small></div><strong>{Math.round(road.condition_score||0)}/100</strong><button className="text-btn" onClick={()=>onRoadSelect(road)}>View on map <MapPin size={13}/></button></div>)}{!roads.some(r=>r.status==='Good')&&<Empty title="No good-condition roads recorded" text="The imported network may not have been surveyed yet. Good-condition examples appear in the synthetic demonstration network."/>}</div></section>
    <div className="content-grid map-first"><section className="panel map-panel"><div className="panel-head"><div><div className="eyebrow">GEOSPATIAL MONITORING</div><h3>Karachi road network</h3><p>Condition-coded corridors and inspection signals</p></div><div className="panel-tools"><select className="small-select" value={mapFilter} onChange={e=>setMapFilter(e.target.value)}><option>All</option><option>Good</option><option>Fair</option><option>Poor</option><option>Critical</option><option>Insufficient data</option></select><button className="icon-btn" onClick={()=>onNavigate('map')} title="Open full map"><MaximizeIcon/></button></div></div><MapControls layers={layers} onChange={setLayers}/><FitMap graph={graph} roads={filteredRoads} defects={defects} citizenReports={reports} sensorEvents={sensorEvents} routeResult={routeResult} selectedRoad={selectedRoad} onRoadSelect={onRoadSelect} onDefectSelect={onDefectSelect} onCitizenSelect={onCitizenSelect} layers={layers}/><div className="map-legend">{['Good','Fair','Poor','Critical','Insufficient data'].map(s=><span key={s}><i style={{background:statusColor(s)}}/>{s}</span>)}</div></section><section className="panel side-summary"><div className="panel-head"><div><div className="eyebrow">LIVE TRIAGE</div><h3>Priority watchlist</h3><p>Highest current triage scores</p></div><button className="text-btn" onClick={()=>onNavigate('roads')}>View all <ArrowRight size={14}/></button></div><div className="watch-list">{[...roads].filter(r=>r.condition_score!=null&&r.status!=='Insufficient data').sort((a,b)=>(100-b.condition_score)-(100-a.condition_score)).slice(0,6).map(r=><button key={r.id} className="watch-item" onClick={()=>onRoadSelect(r)}><span className="watch-dot" style={{background:statusColor(r.status)}}/><span className="watch-info"><b>{r.name}</b><small>{r.observation_count} observations • {r.length_km.toFixed(1)} km</small></span><strong>{Math.round(r.condition_score)}<small>/100</small></strong><ChevronRight size={14}/></button>)}</div><div className="side-bottom"><div><b>{data?.citizen_reports ?? 0}</b><span>Citizen reports</span></div><div><b>{data?.repairs ?? 0}</b><span>Repair records</span></div><div><b>{graph?.nodes?.length ?? 0}</b><span>Network nodes</span></div></div></section></div>
    <div className="bottom-grid"><section className="panel"><div className="panel-head"><div><div className="eyebrow">FIELD OPERATIONS</div><h3>Survey activity</h3><p>Latest simulated / ingested vibration readings</p></div>{['super_admin','official','inspector'].includes(user?.role)&&<button className="text-btn" onClick={()=>onNavigate('devices')}>Device fleet <ArrowRight size={14}/></button>}</div><div className="activity-summary"><div className="activity-number">{data?.observations ?? 0}</div><div><b>Sensor observations stored</b><span>Each record retains GPS quality, signal strength and calibration fields.</span></div><Badge tone="warning">Mixed / simulated</Badge></div>{['super_admin','official','inspector'].includes(user?.role)&&<button className="btn soft" onClick={runSimulation}><Zap size={15}/> Generate sample motorcycle readings</button>}</section><section className="panel"><div className="panel-head"><div><div className="eyebrow">DECISION SUPPORT</div><h3>Quick actions</h3><p>Common field and maintenance tasks</p></div></div>{user?.role==='citizen'?<div className="quick-grid"><button onClick={()=>onNavigate('citizen')}><MapPin/><b>Report road damage</b><span>Submit a new issue</span></button><button onClick={()=>onNavigate('map')}><Map/><b>Explore road map</b><span>View public road data</span></button></div>:<div className="quick-grid"><button onClick={()=>onNavigate('routing')}><Route/><b>Plan inspection</b><span>Route algorithms</span></button><button onClick={()=>onNavigate('defects')}><AlertTriangle/><b>Review defects</b><span>Verify damage records</span></button>{['super_admin','official','inspector'].includes(user?.role)&&<button onClick={()=>onNavigate('repairs')}><Wrench/><b>Log a repair</b><span>Record maintenance</span></button>}<button onClick={()=>onNavigate('analytics')}><BarChart3/><b>View analytics</b><span>Export reports</span></button></div>}</section></div></div>;
}
function MaximizeIcon(){return <Layers3 size={16}/>}

function RoadMapPage(props) {
  const [term,setTerm]=useState(''); const [filter,setFilter]=useState('All');
  const [defectStatusFilter,setDefectStatusFilter]=useState('All'); const [defectTypeFilter,setDefectTypeFilter]=useState('All');
  const [selectedFeature,setSelectedFeature]=useState(null);
  const [showLegend,setShowLegend]=useState(true);
  const [utilityVisibility,setUtilityVisibility]=useState({});
  const [weather,setWeather]=useState(null); const [weatherError,setWeatherError]=useState('');
  const allRoads=props.roads; const allCitizenReports=props.reports||[];
  const weatherPoint=useMemo(()=>{const valid=allRoads.filter(r=>Number.isFinite(Number(r.latitude))&&Number.isFinite(Number(r.longitude)));return valid.length?{lat:valid.reduce((sum,r)=>sum+Number(r.latitude),0)/valid.length,lon:valid.reduce((sum,r)=>sum+Number(r.longitude),0)/valid.length}:{lat:24.89,lon:67.075}},[allRoads]);
  const roads=allRoads.filter(r=>(`${r.name} ${r.from_node} ${r.to_node}`).toLowerCase().includes(term.toLowerCase()));
  const defects=props.defects.filter(d=>!term||(`${d.defect_type} ${d.description||''} ${d.id}`).toLowerCase().includes(term.toLowerCase()));
  const citizenReports=allCitizenReports.filter(r=>!term||(`${r.defect_type} ${r.description||''} ${r.id}`).toLowerCase().includes(term.toLowerCase()));
  const utilities=props.graph?.infrastructure_layers||[];
  useEffect(()=>{let active=true;api(`/weather?latitude=${weatherPoint.lat.toFixed(5)}&longitude=${weatherPoint.lon.toFixed(5)}&history_days=7`).then(value=>{if(active)setWeather(value)}).catch(e=>{if(active)setWeatherError(e.message)});return()=>{active=false}},[weatherPoint.lat,weatherPoint.lon]);
  useEffect(()=>{setUtilityVisibility(prev=>{const next={...prev};utilities.forEach(l=>{if(next[l.id]===undefined)next[l.id]=true});return next})},[utilities.length]);
  useEffect(()=>{if(props.focusTarget)setSelectedFeature(props.focusTarget)},[props.focusTarget?.nonce,props.focusTarget?.kind,props.focusTarget?.data?.id,props.focusTarget?.data?.latitude,props.focusTarget?.data?.longitude]);
  function inspect(item){setSelectedFeature(item); if(item?.kind==='road')props.onRoadSelect?.(item.data);}
  return <div className="map-fullscreen-shell">
    <div className="map-stage"><FitMap {...props} roads={roads} defects={defects} citizenReports={citizenReports} sensorEvents={props.sensorEvents||[]} mapSearchTerm={term} roadFilter={filter} defectStatusFilter={defectStatusFilter} defectTypeFilter={defectTypeFilter} infrastructureLayers={utilities} utilityVisibility={utilityVisibility} onRoadSelect={inspect} onDefectSelect={inspect} onCitizenSelect={inspect} onSensorSelect={inspect} onInfrastructureSelect={inspect}/>
      <div className="map-overlay-header"><div><div className="eyebrow">KARACHI • GEOSPATIAL OPERATIONS</div><h2>Road & Infrastructure Map</h2><span>Click a line, red marker, junction or utility asset to understand it.</span></div><div className="map-overlay-actions"><div className="map-search"><Search size={15}/><input value={term} onChange={e=>setTerm(e.target.value)} placeholder="Search roads, defects or junction IDs"/></div><select value={filter} onChange={e=>setFilter(e.target.value)} aria-label="Filter road condition"><option value="All">All road conditions</option>{['Good','Fair','Poor','Critical','Insufficient data'].map(x=><option key={x}>{x}</option>)}</select><select value={defectStatusFilter} onChange={e=>setDefectStatusFilter(e.target.value)} aria-label="Filter defect review status"><option value="All">All defect statuses</option>{['Needs review','Verified','Assigned for repair','Resolved','Rejected','Ignored by location rule','Submitted','Under review'].map(x=><option key={x}>{x}</option>)}</select><select value={defectTypeFilter} onChange={e=>setDefectTypeFilter(e.target.value)} aria-label="Filter defect type"><option value="All">All defect types</option>{['Pothole','Longitudinal crack','Transverse crack','Alligator cracking','Rough surface','Uneven road','Road settlement','Raised manhole','Other'].map(x=><option key={x}>{x}</option>)}</select><button className="icon-btn" title="Refresh map data" onClick={props.refresh}><RefreshCw size={15}/></button><button className="icon-btn" title="Show or hide map legend" onClick={()=>setShowLegend(v=>!v)}><CircleHelp size={16}/></button>{props.onExit&&<button className="btn soft map-exit-button" aria-label="Close map and return to previous section" title="Close map and return to the previous section" onClick={props.onExit}><ArrowLeft size={15}/> Back to {props.backLabel||'previous page'}</button>}</div></div>
      <div className="map-overlay-controls"><MapControls layers={props.layers} onChange={props.setLayers} compact/><div className="map-weather-chip"><CloudSun size={17}/><div><b>{weather?.current?.temperature_2m!=null?`${Math.round(weather.current.temperature_2m)}°C`:'Weather'}</b><span>{weather?.current?.relative_humidity_2m!=null?`${weather.current.relative_humidity_2m}% humidity`:weatherError?'Weather unavailable':'Fetching Karachi weather'}</span></div><small>Open-Meteo</small></div></div>
      {showLegend&&<div className="map-explain-legend"><div className="map-legend-heading"><b>Map key — what am I seeing?</b><button onClick={()=>setShowLegend(false)} title="Close legend"><X size={14}/></button></div>
        {[['Good','#14b88a','Green road: score 80–100, better observed condition.'],['Fair','#e5aa38','Yellow road: score 60–79, some deterioration.'],['Poor','#f08b43','Orange road: score 35–59, inspection is important.'],['Critical','#df5b61','Red road: score below 35, urgent engineering review.'],['Insufficient data','#8393a5','Grey road: mapped, but not enough surveys for a score.']].map(([name,color,desc])=><div className="legend-explain-row" key={name}><i style={{background:color}}/><div><b>{name}</b><span>{desc}</span></div></div>)}
        <div className="legend-explain-row"><i className="legend-defect-dot"/><div><b>Red circular marker</b><span>A reported defect. Larger markers indicate higher reported severity, not physical size.</span></div></div>
        <div className="legend-explain-row"><i className="legend-citizen-dot"/><div><b>Blue circular marker</b><span>A citizen-submitted report. It is not verified until an inspector reviews it.</span></div></div>
        <div className="legend-explain-row"><i className="legend-vibration-dot"/><div><b>Purple circular marker</b><span>A GPS-linked vibration event from a motorcycle device. Synthetic events are labelled in the details.</span></div></div>
        <div className="legend-explain-row"><i className="legend-junction-dot"/><div><b>Dark dot</b><span>A road-network junction used as a state in route-search algorithms.</span></div></div>
        <div className="legend-explain-row"><i className="legend-route-line"/><div><b>Bright green thick line</b><span>The currently calculated inspection route, when one is active.</span></div></div>
        <small>Road colours only show the system's recorded score bands. OSM geometry alone does not prove road condition.</small>
      </div>}
      {utilities.length>0&&<div className="map-utility-list"><b>Utility map layers</b>{utilities.map(l=><label key={l.id}><input type="checkbox" checked={utilityVisibility[l.id]!==false} onChange={e=>setUtilityVisibility(v=>({...v,[l.id]:e.target.checked}))}/><i style={{background:l.color}}/><span>{l.name}</span></label>)}<button className="text-btn" onClick={()=>props.onNavigate?.('utility')}>Manage utility maps <ArrowRight size={13}/></button></div>}
      {selectedFeature&&<div className="map-feature-inspector"><div className="map-inspector-head"><div><div className="eyebrow">SELECTED MAP FEATURE</div><b>{selectedFeature.kind==='road'?selectedFeature.data.name:selectedFeature.kind==='defect'?`${selectedFeature.data.defect_type} #${selectedFeature.data.id}`:selectedFeature.kind==='citizen'?`Citizen report #${selectedFeature.data.id}`:selectedFeature.kind==='sensor'?`Vibration event #${selectedFeature.data.id}`:selectedFeature.data.layer.name}</b></div><button className="icon-btn" onClick={()=>setSelectedFeature(null)}><X size={15}/></button></div>
        {selectedFeature.kind==='road'?<><div className="map-inspector-metrics"><span><b>{selectedFeature.data.condition_score==null?'—':Math.round(selectedFeature.data.condition_score)+'/100'}</b>Condition score</span><span><b>{selectedFeature.data.status}</b>Condition band</span><span><b>{selectedFeature.data.observation_count}</b>Sensor observations</span></div><p>{selectedFeature.data.condition_score==null?'This road has not been assessed because it lacks enough independent observations.':'This score is calculated from stored, reviewed evidence. It is not a visual estimate from the map.'}</p><small>Source: {selectedFeature.data.source} • {selectedFeature.data.simulated?'Synthetic demo data':'Recorded data'}</small></>:
        selectedFeature.kind==='defect'?<><div className="map-inspector-metrics"><span><b>{severityLabel(selectedFeature.data.severity)}</b>Reported severity</span><span><b>{Math.round((selectedFeature.data.confidence||0)*100)}%</b>Confidence</span><span><b>{selectedFeature.data.status}</b>Review status</span></div><p>{selectedFeature.data.description||'No extra description was supplied.'}</p>{selectedFeature.data.image_url&&<img className="map-inspector-photo" src={assetUrl(selectedFeature.data.image_url)} alt="Synthetic example road damage report"/>}<Badge tone={selectedFeature.data.simulated?'warning':'success'}>{selectedFeature.data.simulated?'Synthetic demo report':'Submitted record'}</Badge><small>Marker means the issue was reported or detected. It is not confirmed until inspected.</small></>:
        selectedFeature.kind==='citizen'?<><div className="map-inspector-metrics"><span><b>{selectedFeature.data.defect_type}</b>Report type</span><span><b>{selectedFeature.data.status}</b>Status</span><span><b>{date(selectedFeature.data.created_at)}</b>Reported</span></div><p>{selectedFeature.data.description||'No extra description was supplied.'}</p>{selectedFeature.data.photo_url&&<img className="map-inspector-photo" src={assetUrl(selectedFeature.data.photo_url)} alt="Citizen report evidence"/>}<Badge tone={selectedFeature.data.is_simulated?'warning':'info'}>{selectedFeature.data.is_simulated?'Synthetic demo report':'Citizen submission'}</Badge><small>Citizen reports are not confirmed defects until reviewed by an authorised inspector.</small></>:
        selectedFeature.kind==='sensor'?<><div className="map-inspector-metrics"><span><b>{selectedFeature.data.classification}</b>Event class</span><span><b>{selectedFeature.data.confidence==null?'—':Math.round(selectedFeature.data.confidence*100)+'%'}</b>Confidence</span><span><b>{selectedFeature.data.speed_kmh??'—'} km/h</b>Speed</span></div><p>Device: {selectedFeature.data.device_id||'Not recorded'} • Recorded: {date(selectedFeature.data.created_at||selectedFeature.data.observed_at)}</p><p>Model mode: {selectedFeature.data.mode||'Single-sample sensor record'}. Synthetic: {selectedFeature.data.simulated?'Yes':'No'}.</p><Badge tone={selectedFeature.data.simulated?'warning':'info'}>{selectedFeature.data.simulated?'Synthetic event':'Recorded event'}</Badge><small>Vibration is a road-impact signal. It cannot prove a pothole by itself; bumps, manholes and crossings can produce similar readings.</small></>:
        <><div className="map-inspector-metrics"><span><b>{selectedFeature.data.layer.category}</b>Utility type</span><span><b>{selectedFeature.data.layer.feature_count}</b>Features in layer</span></div><p>Source file: {selectedFeature.data.layer.source_filename}</p><p>Feature attributes: {JSON.stringify(selectedFeature.data.properties||{}).slice(0,380)}</p><small>Map geometry is supplied by the uploaded file. Confirm its date, accuracy and authority before operational use.</small></>}
      </div>}
      <div className="map-bottom-help"><Info size={14}/> Tip: click a coloured road, red defect marker, blue citizen report, or utility line for details.</div>
    </div>
  </div>;
}

function UtilityLayersPage({layers=[],refresh,onNotify}) {
  const [name,setName]=useState(''); const [category,setCategory]=useState('water'); const [color,setColor]=useState('#1686c7');
  const [file,setFile]=useState(null); const [busy,setBusy]=useState(false);
  async function upload(e){e.preventDefault();if(!file)return onNotify('Choose a GeoJSON file first.',true);setBusy(true);try{const form=new FormData();form.append('name',name);form.append('category',category);form.append('color',color);form.append('file',file);const result=await api('/infrastructure-layers',{method:'POST',body:form});onNotify(`Added ${result.name} with ${result.feature_count} map features`);setName('');setFile(null);e.target.reset();refresh()}catch(err){onNotify(err.message,true)}finally{setBusy(false)}}
  async function remove(layer){if(!confirm(`Delete the ${layer.name} map layer?`))return;try{await api(`/infrastructure-layers/${layer.id}`,{method:'DELETE'});onNotify(`Deleted ${layer.name}`);refresh()}catch(e){onNotify(e.message,true)}}
  return <div className="page-stack"><SectionTitle eyebrow="CUSTOM INFRASTRUCTURE GIS" title="Add your own map layers" subtitle="Upload utility networks such as water lines, gas pipelines, sewer lines, power cables or telecom routes." action={<button className="btn soft" onClick={refresh}><RefreshCw size={15}/> Refresh layers</button>}/>
    <div className="notice-bar"><Layers3 size={17}/><div><b>Supported format:</b> GeoJSON (.geojson or .json), with coordinates in WGS84 / EPSG:4326. You can export this format from QGIS. The original source is retained as a layer record.</div></div>
    <div className="content-grid utility-upload-grid"><section className="panel"><div className="panel-head"><div><h3>Upload an infrastructure map</h3><p>Choose its name, type, display colour and GeoJSON file.</p></div><Upload size={19}/></div><form className="form-grid" onSubmit={upload}><label>Layer name<input value={name} onChange={e=>setName(e.target.value)} placeholder="e.g. Gulshan water supply lines" minLength="2" maxLength="140" required/></label><label>Infrastructure type<select value={category} onChange={e=>setCategory(e.target.value)}>{[['water','Water pipeline'],['gas','Gas pipeline'],['sewer','Sewer / wastewater'],['drainage','Stormwater drainage'],['electricity','Electricity network'],['telecom','Telecommunications'],['custom','Other infrastructure']].map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label><label>Map line colour<input type="color" value={color} onChange={e=>setColor(e.target.value)}/></label><label>GeoJSON file<input type="file" accept=".geojson,.json,application/geo+json,application/json" onChange={e=>setFile(e.target.files?.[0]||null)} required/></label><div className="form-actions span-2"><button className="btn primary" disabled={busy}>{busy?'Uploading map…':'Upload map layer'} <Upload size={15}/></button></div></form><div className="privacy-note"><Info size={15}/> For a shapefile, open it in QGIS, set the CRS to EPSG:4326, then Export → Save Features As → GeoJSON. Each feature can contain attributes such as pipeline material, diameter, installation year or ownership.</div></section>
    <section className="panel"><div className="panel-head"><div><h3>Your infrastructure layers</h3><p>{layers.length} uploaded layers are stored in the project database.</p></div><Badge tone="info">{layers.length} layers</Badge></div>{layers.length? <div className="utility-layer-list">{layers.map(l=><div className="utility-layer-card" key={l.id}><i style={{background:l.color}}/><div><b>{l.name}</b><span>{l.category} • {l.feature_count} features</span><small>{l.source_filename} • uploaded by {l.created_by}</small></div><button className="icon-btn danger" title="Delete map layer" onClick={()=>remove(l)}><Trash2 size={15}/></button></div>)}</div>:<Empty title="No utility maps uploaded" text="Your water, gas and other infrastructure layers will appear here."/>}</section></div>
    <section className="panel"><div className="panel-head"><div><h3>Ready-to-use sample utility maps</h3><p>Download a synthetic GeoJSON file, then upload it above to create your own layer.</p></div><Badge tone="warning">Synthetic samples</Badge></div><div className="sample-utility-grid">{[{name:'Water distribution',type:'water',file:'demo-water-lines.geojson',colour:'#1686c7'},{name:'Gas pipeline',type:'gas',file:'demo-gas-pipeline.geojson',colour:'#d18b35'},{name:'Sewer network',type:'sewer',file:'demo-sewer-network.geojson',colour:'#8a68b1'},{name:'Storm drainage',type:'drainage',file:'demo-storm-drainage.geojson',colour:'#169b83'},{name:'Electricity route',type:'electricity',file:'demo-electricity-network.geojson',colour:'#d6a72c'},{name:'Telecom duct',type:'telecom',file:'demo-telecom-duct.geojson',colour:'#7765c7'}].map(item=><article className="sample-utility-card" key={item.file}><i style={{background:item.colour}}/><div><b>{item.name}</b><small>{item.type.toUpperCase()} • {item.file}</small><a href={`${API.replace(/\/api$/,'')}/demo-utility-layers/${item.file}`} download><ArrowDownToLine size={13}/> Download sample map</a></div></article>)}</div><p className="muted-text">These six example networks are made-up line layouts around Karachi for testing the map upload and overlay tools. They are not official utility records.</p></section>
    <section className="panel"><h3>How the uploaded map will be shown</h3><p className="muted-text">Open Live road map and turn on “Utility overlays”. Each uploaded layer gets its own colour and visibility switch. Clicking a pipe or utility feature opens its stored attributes. Utility proximity is displayed as context only; it does not prove the utility caused nearby road damage.</p><div className="need-grid"><div><Layers3 size={16}/> Water lines</div><div><Layers3 size={16}/> Gas pipelines</div><div><Layers3 size={16}/> Sewer and drainage</div><div><Layers3 size={16}/> Power and telecom</div></div></section>
  </div>;
}

function Score({score}) { if(score==null)return <span className="score-cell score-unavailable"><b>—</b><small>Not assessed</small></span>; return <span className="score-cell"><b>{Math.round(score)}</b><span className="score-track"><i style={{width:`${Math.max(0,Math.min(100,score))}%`,background:score>=80?'#14b88a':score>=60?'#e5aa38':score>=35?'#f08b43':'#df5b61'}}/></span></span>; }

function RoutingPage({graph,routeResult,setRouteResult,onNotify}) {
  const nodes=graph?.nodes||[]; const [start,setStart]=useState('Saddar'); const [goal,setGoal]=useState('Airport'); const [algorithm,setAlgorithm]=useState('astar'); const [loading,setLoading]=useState(false); const [planTargets,setPlanTargets]=useState(['Gulshan','Clifton']); const [priority,setPriority]=useState({Gulshan:5,Clifton:4}); const [plan,setPlan]=useState(null); const [targetSearch,setTargetSearch]=useState(''); const [targetCandidate,setTargetCandidate]=useState(''); const [routeReport,setRouteReport]=useState(''); const [routeReportMode,setRouteReportMode]=useState(''); const [reportBusy,setReportBusy]=useState(false); const [routeReportProgress,setRouteReportProgress]=useState('');
  useEffect(()=>{if(nodes.length){const nextStart=nodes.some(n=>n.id===start)?start:nodes[0].id;const nextGoal=nodes.some(n=>n.id===goal)?goal:nodes[Math.min(5,nodes.length-1)].id;if(nextStart!==start)setStart(nextStart);if(nextGoal!==goal)setGoal(nextGoal);setPlanTargets(prev=>{const valid=prev.filter(id=>nodes.some(n=>n.id===id)&&id!==nextStart);return valid.length?valid:nodes.map(n=>n.id).filter(id=>id!==nextStart).slice(0,2)});if(!targetCandidate||!nodes.some(n=>n.id===targetCandidate))setTargetCandidate(nodes.find(n=>n.id!==nextStart)?.id||'')}},[nodes.length]);
  async function run(){setLoading(true);setRouteReport('');setRouteReportMode('');try{const data=await api('/route',{method:'POST',body:JSON.stringify({start,goal,algorithm})});setRouteResult(data);onNotify(`${algorithm.toUpperCase()} route calculated`)}catch(e){onNotify(e.message,true)}finally{setLoading(false)}}
  async function runPlan(){setLoading(true);setRouteReport('');setRouteReportMode('');try{const data=await api('/route/inspection-plan',{method:'POST',body:JSON.stringify({start,targets:planTargets,priority})});setPlan(data);setRouteResult(data);onNotify('Multi-stop inspection plan generated')}catch(e){onNotify(e.message,true)}finally{setLoading(false)}}
  async function generateRouteBrief(){if(!routeResult?.path?.length)return;setReportBusy(true);setRouteReportProgress('Queueing route briefing…');try{const result=await submitReportJob('/llm/jobs/route-report',{path:routeResult.path,algorithm:routeResult.algorithm||algorithm,total_distance_km:Number(routeResult.total_distance_km||0),total_cost_units:Number(routeResult.total_cost_units||0),targets_ordered:routeResult.targets_ordered||[]},setRouteReportProgress);setRouteReport(result.report||'No report text was returned.');setRouteReportMode(result.report_mode||'facts-only fallback');if(!result.available)onNotify('Ollama did not complete this report. A labelled facts-only route briefing is shown instead.',true)}catch(e){setRouteReport(`## Report could not be generated\n\n${e.message}\n\nCheck the backend log for the exact error.`);setRouteReportMode('Generation error');onNotify(e.message,true)}finally{setReportBusy(false);setRouteReportProgress('')}}
  const concepts=[['A* Search','f(n) = g(n) + h(n)','Optimizes route distance with a heuristic.','Optimal only when heuristic and costs meet the required conditions.'],['Uniform Cost Search','g(n)','Expands the lowest accumulated maintenance-cost path.','Optimal with non-negative edge costs.'],['Breadth-First Search','FIFO by depth','Explores nearby connected roads, one hop layer at a time.','Finds minimum hops, not minimum kilometres.'],['Greedy Best-First','h(n)','Chooses the road node estimated closest to the goal.','Fast heuristic, but not guaranteed to be optimal.'],['State-Space Representation','S = (V, E, state, cost)','Junctions are states; roads are actions with distance, risk and cost.','The graph changes when a new road network is imported.']];
  return <div className="page-stack"><SectionTitle eyebrow="UNIVERSITY ALGORITHM LAB" title="Inspection route planner" subtitle="Compare the five required AI search concepts on the current Karachi road graph." action={<Badge tone={graph?.source==='OpenStreetMap'?'success':'warning'}>{graph?.source==='OpenStreetMap'?'OpenStreetMap graph':'Demonstration graph'}</Badge>}/><div className="routing-layout"><section className="panel route-config"><div className="eyebrow">SINGLE DESTINATION ROUTE</div><h3>Build a route</h3><p>Choose a starting junction, a destination and a search strategy.</p><label>Starting point<select value={start} onChange={e=>setStart(e.target.value)}>{nodes.map(n=><option key={n.id}>{n.id}</option>)}</select></label><label>Destination<select value={goal} onChange={e=>setGoal(e.target.value)}>{nodes.map(n=><option key={n.id}>{n.id}</option>)}</select></label><label>Search algorithm<select value={algorithm} onChange={e=>setAlgorithm(e.target.value)}><option value="astar">A* Search</option><option value="ucs">Uniform Cost Search</option><option value="bfs">Breadth-First Search</option><option value="greedy">Greedy Best-First</option></select></label><button className="btn primary wide" onClick={run} disabled={loading}>{loading?'Calculating…':'Calculate route'} <ArrowRight size={15}/></button><div className="route-tip"><CircleHelp size={16}/><span>Each algorithm solves a different objective. Compare distance, cost, hops and explored nodes rather than assuming all outputs should match.</span></div></section><section className="panel route-result-panel"><div className="panel-head"><div><div className="eyebrow">VISUAL EXPLORATION</div><h3>Search result</h3><p>Visited nodes and the resulting path</p></div>{routeResult&&<Badge tone="success">Calculated</Badge>}</div>{routeResult?<><div className="route-kpis"><div><span>Distance</span><b>{routeResult.total_distance_km} <small>km</small></b></div><div><span>Cost units</span><b>{routeResult.total_cost_units}</b></div><div><span>Road hops</span><b>{routeResult.hops}</b></div><div><span>Expanded</span><b>{routeResult.explored?.length||0}</b></div></div><div className="route-path">{routeResult.path?.map((n,i)=><React.Fragment key={`${n}-${i}`}><span className={i===0?'first':i===routeResult.path.length-1?'last':''}>{n}</span>{i<routeResult.path.length-1&&<ArrowRight size={14}/>}</React.Fragment>)}</div><div className="explored-wrap"><b>Search expansion order</b><div className="explored-nodes">{routeResult.explored?.map((n,i)=><span key={`${n}-${i}`}><small>{i+1}</small>{n}</span>)}</div></div><p className="muted-small">{routeResult.optimality_note}</p><div className="route-report-action"><button className="btn primary" onClick={generateRouteBrief} disabled={reportBusy}>{reportBusy?'Preparing route briefing…':'Generate AI route briefing'} <Sparkles size={15}/></button>{reportBusy&&<small className="report-job-progress">{routeReportProgress||'The report is being prepared in the background.'}</small>}<span>Includes the nearby road condition, defect reports, repair history and a 365-day monthly weather overview for the route area.</span></div></>:<div className="route-empty"><div className="empty-icon"><Route size={23}/></div><b>No route calculated</b><span>Choose your route settings and run an algorithm to see its path and search steps.</span></div>}</section></div><section className="panel map-panel"><div className="panel-head"><div><div className="eyebrow">ROUTE GEOGRAPHY</div><h3>Calculated path on map</h3><p>The green line shows the current route result.</p></div></div><FitMap graph={graph} roads={[]} defects={[]} routeResult={routeResult} selectedRoad={null} onRoadSelect={()=>{}} onDefectSelect={()=>{}} layers={{roads:true,defects:false}}/></section>{routeReport&&<section className="panel route-ai-report"><div className="panel-head"><div><div className="eyebrow">ROUTE-SPECIFIC INTELLIGENCE</div><h3>Inspection mission briefing</h3><p>Evidence and weather context for the exact route currently selected.</p></div><Badge tone={routeReportMode==='Ollama AI report'?'success':'warning'}>{routeReportMode}</Badge></div><ReportReader text={routeReport}/></section>}<section className="panel multi-stop"><div className="panel-head"><div><div className="eyebrow">MOTORCYCLE INSPECTION MISSION</div><h3>Multi-stop inspection plan</h3><p>Assign inspection priorities, then connect each target using A* route legs.</p></div><Badge tone="info">Heuristic mission planning</Badge></div><div className="mission-controls"><label>Starting junction<select value={start} onChange={e=>{const value=e.target.value;setStart(value);setPlanTargets(prev=>prev.filter(id=>id!==value));if(targetCandidate===value)setTargetCandidate(nodes.find(n=>n.id!==value)?.id||'')}}>{nodes.map(n=><option key={n.id} value={n.id}>{n.id}</option>)}</select></label><div className="target-search-row"><input value={targetSearch} onChange={e=>setTargetSearch(e.target.value)} placeholder="Search a junction ID or area"/><select value={targetCandidate} onChange={e=>setTargetCandidate(e.target.value)}>{nodes.filter(n=>n.id!==start&&(!targetSearch||n.id.toLowerCase().includes(targetSearch.toLowerCase()))).slice(0,120).map(n=><option key={n.id} value={n.id}>{n.id}</option>)}</select><button type="button" className="btn soft" disabled={!targetCandidate||planTargets.includes(targetCandidate)||planTargets.length>=12} onClick={()=>setPlanTargets(prev=>[...prev,targetCandidate])}>Add target <Plus size={14}/></button></div><div className="selected-targets">{planTargets.map(id=><div key={id} className="selected-target"><span>{id}</span><label>Priority<select value={priority[id]??3} onChange={e=>setPriority(prev=>({...prev,[id]:Number(e.target.value)}))}>{[1,2,3,4,5].map(v=><option key={v} value={v}>{v}</option>)}</select></label><button type="button" aria-label={`Remove ${id}`} onClick={()=>setPlanTargets(prev=>prev.filter(x=>x!==id))}><X size={13}/></button></div>)}</div><button className="btn primary" onClick={runPlan} disabled={loading||!planTargets.length}>Generate mission <Navigation size={15}/></button></div>{plan&&<div className="mission-result"><b>Recommended target order</b><div>{plan.targets_ordered.map((t,i)=><span key={t}>{i+1}. {t}</span>)}</div><p>{plan.total_distance_km} km • {plan.total_cost_units} cost units</p><small>{plan.optimality_note}</small></div>}</section><section className="concept-grid">{concepts.map((c,i)=><div className="concept-card" key={c[0]}><div className="concept-number">0{i+1}</div><h3>{c[0]}</h3><code>{c[1]}</code><p>{c[2]}</p><small>{c[3]}</small></div>)}</section></div>;
}

function DefectsPage({defects,roads,refresh,onNotify,onDefectSelect,user}) {
  const [status,setStatus]=useState('All'); const [type,setType]=useState('All'); const [showForm,setShowForm]=useState(false); const [form,setForm]=useState({road_id:'',defect_type:'Pothole',severity:3,confidence:.7,latitude:'',longitude:'',description:''}); const [busy,setBusy]=useState(false);
  const types=[...new Set(defects.map(d=>d.defect_type))]; const filtered=defects.filter(d=>(status==='All'||d.status===status)&&(type==='All'||d.defect_type===type));
  async function create(e){e.preventDefault();setBusy(true);try{const road=roads.find(r=>r.id===form.road_id);await api('/defects',{method:'POST',body:JSON.stringify({...form,road_id:form.road_id||null,latitude:Number(form.latitude||road?.latitude),longitude:Number(form.longitude||road?.longitude),severity:Number(form.severity),confidence:Number(form.confidence),source:'manual'})});onNotify('Defect record added');setShowForm(false);refresh()}catch(e){onNotify(e.message,true)}finally{setBusy(false)}}
  async function update(d,statusValue){try{await api(`/defects/${d.id}`,{method:'PATCH',body:JSON.stringify({status:statusValue})});onNotify(`Defect marked ${statusValue.toLowerCase()}`);refresh()}catch(e){onNotify(e.message,true)}}
  return <div className="page-stack"><SectionTitle eyebrow="DEFECT MANAGEMENT" title="Road defect register" subtitle="Review the evidence, update verification status and retain each record's source." action={['super_admin','official','inspector'].includes(user?.role)&&<button className="btn primary" onClick={()=>setShowForm(!showForm)}><Plus size={15}/> Add defect</button>}/>{showForm&&<section className="panel form-panel"><div className="panel-head"><div><h3>New defect observation</h3><p>Record a field or manually inspected road issue.</p></div><button className="icon-btn" onClick={()=>setShowForm(false)}><X size={16}/></button></div><form className="form-grid" onSubmit={create}><label>Road segment<select value={form.road_id} onChange={e=>{const r=roads.find(x=>x.id===e.target.value);setForm({...form,road_id:e.target.value,latitude:r?.latitude||'',longitude:r?.longitude||''})}}><option value="">Not matched</option>{roads.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label><label>Defect type<select value={form.defect_type} onChange={e=>setForm({...form,defect_type:e.target.value})}>{['Pothole','Longitudinal crack','Transverse crack','Alligator cracking','Rough surface','Uneven road','Road settlement','Raised manhole','Other'].map(x=><option key={x}>{x}</option>)}</select></label><label>Severity (1–5)<select value={form.severity} onChange={e=>setForm({...form,severity:e.target.value})}>{[1,2,3,4,5].map(x=><option key={x} value={x}>{x} — {severityLabel(x)}</option>)}</select></label><label>Confidence (0–1)<input type="number" min="0" max="1" step=".01" value={form.confidence} onChange={e=>setForm({...form,confidence:e.target.value})}/></label><label>Latitude<input type="number" step="any" value={form.latitude} onChange={e=>setForm({...form,latitude:e.target.value})} required/></label><label>Longitude<input type="number" step="any" value={form.longitude} onChange={e=>setForm({...form,longitude:e.target.value})} required/></label><label className="span-2">Description<textarea rows="2" value={form.description} onChange={e=>setForm({...form,description:e.target.value})} placeholder="Add inspection notes and supporting evidence…"/></label><div className="form-actions span-2"><button type="button" className="btn soft" onClick={()=>setShowForm(false)}>Cancel</button><button className="btn primary" disabled={busy}>{busy?'Saving…':'Save record'}</button></div></form></section>}<section className="panel"><div className="list-toolbar"><div><h3>Reported and detected defects</h3><p>{filtered.length} records matching filters</p></div><div className="toolbar-filters"><select value={status} onChange={e=>setStatus(e.target.value)}><option>All</option>{['Needs review','Verified','Assigned for repair','Resolved','Rejected','Ignored by location rule'].map(x=><option key={x}>{x}</option>)}</select><select value={type} onChange={e=>setType(e.target.value)}><option>All</option>{types.map(x=><option key={x}>{x}</option>)}</select></div></div><Table columns={[{key:'defect_type',label:'Defect'},{key:'road_id',label:'Road ID'},{key:'severity',label:'Severity',render:r=><Badge tone={r.severity>=4?'danger':r.severity>=3?'warning':'muted'}>{severityLabel(r.severity)}</Badge>},{key:'confidence',label:'Confidence',render:r=>`${Math.round(r.confidence*100)}%`},{key:'source',label:'Source',render:r=><Badge tone={r.simulated?'warning':'info'}>{r.source}</Badge>},{key:'status',label:'Status',render:r=><Badge tone={r.status==='Verified'?'success':r.status==='Needs review'?'warning':'muted'}>{r.status}</Badge>},{key:'created_at',label:'Reported',render:r=>date(r.created_at)},{key:'actions',label:'Actions',render:r=><div className="row-actions"><button onClick={()=>onDefectSelect(r)}>Map</button>{r.status==='Needs review'&&<button onClick={()=>update(r,'Verified')}>Verify</button>}</div>}]} rows={filtered}/></section></div>;
}

function DevicesPage({devices,observations,windowEvents,runSimulation,onNotify,refresh,user,onSensorMap}) {
  const canSimulate=['super_admin','official','inspector'].includes(user?.role);
  const [windowResult,setWindowResult]=useState(null); const [windowBusy,setWindowBusy]=useState(false);
  async function demoWindow(){setWindowBusy(true);try{
    // Synthetic window for a UI/API demonstration only; this is not training data.
    const samples=Array.from({length:80},(_,i)=>({ax:Math.sin(i*.21)*.18,ay:Math.cos(i*.17)*.12,az:1+Math.sin(i*.12)*.1+(i>35&&i<43?2.2:0)}));
    const result=await api('/sensors/classify-window',{method:'POST',body:JSON.stringify({samples,device_id:'DEMO-WINDOW',latitude:24.8615,longitude:67.0099,speed_kmh:30,simulated:true})});setWindowResult(result);refresh();
  }catch(e){onNotify(e.message,true)}finally{setWindowBusy(false)}}
  return <div className="page-stack"><SectionTitle eyebrow="FIELD DEVICES" title="Motorcycle survey fleet" subtitle="Manage devices and analyze multi-sample vibration windows." action={canSimulate&&<button className="btn primary" onClick={runSimulation}><Zap size={15}/> Simulate 20 readings</button>}/>
  <div className="stats-grid three"><StatCard label="Registered devices" value={devices.length} note="Configured field units" icon={Smartphone}/><StatCard label="Active devices" value={devices.filter(x=>x.status==='active').length} note="Current status" icon={Activity}/><StatCard label="Sensor observations" value={observations.length} note="Latest readings shown" icon={Gauge}/></div>
  <section className="panel"><div className="panel-head"><div><h3>Window-based vibration analysis</h3><p>Analyze a sequence of sensor samples, not just one accelerometer reading.</p></div><Badge tone="warning">Demo window</Badge></div><button className="btn soft" onClick={demoWindow} disabled={windowBusy}>{windowBusy?'Analyzing…':'Run synthetic 80-sample test'}</button>{windowResult&&<div className="method-note" style={{marginTop:12}}><b>{windowResult.classification}</b> • {windowResult.mode}<p>Event #{windowResult.event_id} saved for review • {windowResult.simulated?'Synthetic demonstration':'Device data'} • GPS: {windowResult.gps?.latitude??'—'}, {windowResult.gps?.longitude??'—'}</p><p>{windowResult.warning||'Classifier prediction from a saved trained model. Review its probabilities and validation before field use.'}</p><p>Feature values: {Object.entries(windowResult.features||{}).slice(0,5).map(([k,v])=>`${k}: ${Number(v).toFixed(3)}`).join(' • ')}</p>{windowResult.probabilities&&<p>Probabilities: {Object.entries(windowResult.probabilities).map(([k,v])=>`${k} ${Math.round(v*100)}%`).join(' • ')}</p>}</div>}</section>
  <section className="panel"><div className="panel-head"><div><h3>Saved vibration-window events</h3><p>Predictions are stored separately from single-sample readings and remain subject to field review.</p></div><Badge tone="warning">{windowEvents.length} events</Badge></div><Table columns={[{key:'device_id',label:'Device'},{key:'classification',label:'Prediction'},{key:'confidence',label:'Confidence',render:r=>r.confidence==null?'Not calibrated':`${Math.round(r.confidence*100)}%`},{key:'mode',label:'Model mode'},{key:'latitude',label:'GPS',render:r=>r.latitude==null?'Not supplied':`${Number(r.latitude).toFixed(5)}, ${Number(r.longitude).toFixed(5)}`},{key:'simulated',label:'Source',render:r=><Badge tone={r.simulated?'warning':'success'}>{r.simulated?'Simulated':'Device'}</Badge>},{key:'created_at',label:'Time',render:r=>date(r.created_at)},{key:'actions',label:'Map',render:r=><div className="row-actions"><button disabled={r.latitude==null||r.longitude==null} onClick={()=>onSensorMap?.(r)}>View point</button></div>}]} rows={windowEvents}/></section>
  <section className="panel"><div className="panel-head"><div><h3>Device registry</h3><p>Starter devices are synthetic and do not represent actual government motorcycles.</p></div><Badge tone="warning">Demo inventory</Badge></div><div className="device-grid">{devices.map(d=><div className="device-card" key={d.id}><div className="device-icon"><Bike size={22}/></div><div className="device-top"><b>{d.name}</b><Badge tone={d.status==='active'?'success':'warning'}>{d.status}</Badge></div><span>{d.id} • {d.motorcycle_id}</span><div className="device-meta"><span>Firmware <b>{d.firmware}</b></span><span>Last seen <b>{date(d.last_seen)}</b></span></div><small>{d.simulated?'Simulated device':'Registered device'}</small></div>)}</div></section>
  <section className="panel"><div className="panel-head"><div><h3>Latest sensor observations</h3><p>Raw sensor features are retained for later analysis.</p></div><button className="text-btn" onClick={refresh}>Refresh <RefreshCw size={14}/></button></div><Table columns={[{key:'device_id',label:'Device'},{key:'classification',label:'Signal classification'},{key:'event_strength',label:'Event strength'},{key:'speed_kmh',label:'Speed',render:r=>`${r.speed_kmh.toFixed(1)} km/h`},{key:'confidence',label:'Confidence',render:r=>`${Math.round(r.confidence*100)}%`},{key:'simulated',label:'Source',render:r=><Badge tone={r.simulated?'warning':'success'}>{r.simulated?'Simulated':'Device'}</Badge>},{key:'observed_at',label:'Time',render:r=>date(r.observed_at)},{key:'actions',label:'Map',render:r=><div className="row-actions"><button onClick={()=>onSensorMap?.(r)}>View point</button></div>}]} rows={observations}/></section></div>;
}
function SecurePhoto({ path }) {
  const [src,setSrc]=useState('');
  useEffect(()=>{
    let active=true; let objectUrl='';
    if (!path) return undefined;
    fetch(API+path,{headers:{Authorization:`Bearer ${getToken()}`}})
      .then(response=>{if(!response.ok)throw new Error('Photo unavailable');return response.blob();})
      .then(blob=>{objectUrl=URL.createObjectURL(blob);if(active)setSrc(objectUrl);})
      .catch(()=>{if(active)setSrc('');});
    return ()=>{active=false;if(objectUrl)URL.revokeObjectURL(objectUrl);};
  },[path]);
  if (path?.startsWith('/demo-evidence/')) return <div className="demo-photo-wrap"><img className="citizen-photo" src={assetUrl(path)} alt="Synthetic demonstration pothole illustration" loading="lazy"/><small>SYNTHETIC DEMO ILLUSTRATION — NOT A REAL CITIZEN PHOTO</small></div>;
  return src ? <img className="citizen-photo" src={src} alt="Uploaded road condition evidence" loading="lazy"/> : null;
}

function CitizenPage({reports,refresh,onNotify,user,onReportMap,graph}) {
  const canReview=['super_admin','official','inspector'].includes(user?.role);
  const [form,setForm]=useState({defect_type:'Pothole',description:'',latitude:'24.8615',longitude:'67.0099',photo_url:null});
  const [loading,setLoading]=useState(false); const [photoBusy,setPhotoBusy]=useState(false); const [photoPreview,setPhotoPreview]=useState('');
  function chooseReportLocation(latitude,longitude){setForm(prev=>({...prev,latitude:latitude.toFixed(6),longitude:longitude.toFixed(6)}));}
  async function uploadPhoto(file){
    if(!file)return;
    const body=new FormData(); body.append('file',file);
    setPhotoBusy(true);
    try{
      const result=await api('/citizen/photos/upload',{method:'POST',body});
      setForm(prev=>({...prev,photo_url:result.photo_url}));
      setPhotoPreview(prev=>{if(prev)URL.revokeObjectURL(prev);return URL.createObjectURL(file)});
      onNotify('Road photo uploaded securely');
    }catch(e){onNotify(e.message,true)}finally{setPhotoBusy(false)}
  }
  async function submit(e){
    e.preventDefault();setLoading(true);
    try{
      const r=await api('/citizen/reports',{method:'POST',body:JSON.stringify({...form,latitude:Number(form.latitude),longitude:Number(form.longitude)})});
      onNotify(`Citizen report #${r.id} submitted`);
      setForm({defect_type:'Pothole',description:'',latitude:'24.8615',longitude:'67.0099',photo_url:null});
      setPhotoPreview(prev=>{if(prev)URL.revokeObjectURL(prev);return ''});
      refresh();
    }catch(e){onNotify(e.message,true)}finally{setLoading(false)}
  }
  async function change(r,status){
    try{await api(`/citizen/reports/${r.id}`,{method:'PATCH',body:JSON.stringify({status})});refresh();onNotify('Report status updated')}
    catch(e){onNotify(e.message,true)}
  }
  return <div className="page-stack"><SectionTitle eyebrow="PUBLIC FEEDBACK" title="Citizen reporting portal" subtitle="Receive road damage reports while keeping public submissions separate from verified inspection evidence."/>
    <div className="content-grid citizen-layout">
      <section className="panel"><div className="eyebrow">NEW SUBMISSION</div><h3>Report a road issue</h3><p>Enter the location and a short description. A report is not a confirmed defect until checked.</p>
        <form className="stack-form" onSubmit={submit}>
          <label>Damage category<select value={form.defect_type} onChange={e=>setForm({...form,defect_type:e.target.value})}>{['Pothole','Longitudinal crack','Transverse crack','Alligator cracking','Rough surface','Flooding / water accumulation','Raised manhole','Other'].map(x=><option key={x}>{x}</option>)}</select></label>
          <label>What did you notice?<textarea rows="4" value={form.description} onChange={e=>setForm({...form,description:e.target.value})} placeholder="Describe the road issue and nearby landmark…"/></label>
          <div className="form-grid"><label>Latitude<input type="number" step="any" value={form.latitude} onChange={e=>setForm({...form,latitude:e.target.value})} required/></label><label>Longitude<input type="number" step="any" value={form.longitude} onChange={e=>setForm({...form,longitude:e.target.value})} required/></label></div>
          <div className="citizen-photo-location-card"><div className="citizen-photo-location-heading"><div><b>Photo evidence and exact location</b><span>Upload the image, then pin the place where it was captured. Both are attached to this report.</span></div><Badge tone="info">GPS location</Badge></div>
            <label>Road photo (JPEG, PNG or WebP; max 8 MB)<input type="file" accept="image/jpeg,image/png,image/webp" onChange={e=>uploadPhoto(e.target.files?.[0])}/></label>
            {photoBusy&&<div className="muted-small">Uploading photo securely…</div>}
            {photoPreview&&<div className="photo-preview"><img src={photoPreview} alt="Selected road evidence preview"/><button type="button" className="text-btn" onClick={()=>{setForm({...form,photo_url:null});setPhotoPreview(prev=>{if(prev)URL.revokeObjectURL(prev);return ''})}}>Remove photo</button></div>}
            <CitizenLocationPicker purpose="photo" graph={graph} latitude={form.latitude} longitude={form.longitude} onPick={chooseReportLocation}/>
          </div>
          <button className="btn primary wide" disabled={loading||photoBusy}>{loading?'Submitting…':'Submit report'} <ArrowRight size={15}/></button>
        </form>
        <div className="privacy-note"><Shield size={15}/> Photos are private to the reporter and authorised staff. This prototype does not collect reporter contact details. Avoid uploading photos containing faces or number plates.</div>
      </section>
      <section className="panel"><div className="panel-head"><div><h3>Submission register</h3><p>Citizens see only their own submissions; authorised staff can review the queue.</p></div><Badge tone="info">{reports.length} reports</Badge></div>
        <div className="citizen-list">{reports.length?reports.map(r=><div className="citizen-item" key={r.id}><div className="citizen-pin"><MapPin size={17}/></div><div className="citizen-body"><b>{r.defect_type} <small>#{r.id}</small></b><p>{r.description||'No description provided'}</p><span>{r.latitude.toFixed(4)}, {r.longitude.toFixed(4)} • {date(r.created_at)}</span>{r.photo_url&&<SecurePhoto path={r.photo_url}/>}<div className="citizen-row"><Badge tone={r.status==='Verified'?'success':r.status==='Rejected'?'danger':'warning'}>{r.status}</Badge><div className="row-actions"><button onClick={()=>onReportMap?.(r)}>Open on map</button>{canReview&&<><button onClick={()=>change(r,'Under review')}>Review</button><button onClick={()=>change(r,'Verified')}>Verify</button><button onClick={()=>change(r,'Rejected')}>Reject</button></>}</div></div></div></div>):<Empty title="No citizen reports"/>}</div>
      </section>
    </div>
  </div>;
}
function RepairsPage({roads,repairs,refresh,onNotify,onRoadSelect}) { const [show,setShow]=useState(false); const [form,setForm]=useState({road_id:'',repair_type:'Pothole patching',department:'Municipal Works',contractor:'',cost_pkr:0,before_score:45,after_score:80,notes:''}); const [busy,setBusy]=useState(false); async function submit(e){e.preventDefault();setBusy(true);try{await api('/repairs',{method:'POST',body:JSON.stringify({...form,cost_pkr:Number(form.cost_pkr),before_score:Number(form.before_score),after_score:form.after_score===''?null:Number(form.after_score)})});onNotify('Repair record saved');setShow(false);refresh()}catch(e){onNotify(e.message,true)}finally{setBusy(false)}}
 return <div className="page-stack"><SectionTitle eyebrow="MAINTENANCE HISTORY" title="Repair verification" subtitle="Track repair cost, work type and road condition before and after maintenance." action={<button className="btn primary" onClick={()=>setShow(!show)}><Plus size={15}/> Record repair</button>}/><div className="stats-grid three"><StatCard label="Repair records" value={repairs.length} note="Stored maintenance entries" icon={Wrench}/><StatCard label="Average improvement" value={repairs.length?Math.round(repairs.filter(r=>r.after_score!=null).reduce((s,r)=>s+(r.after_score-r.before_score),0)/Math.max(1,repairs.filter(r=>r.after_score!=null).length)):'—'} suffix="pts" note="Only records with before / after scores" icon={Activity}/><StatCard label="Recorded cost" value={`₨ ${money(repairs.reduce((s,r)=>s+r.cost_pkr,0))}`} note="PKR totals; includes demo data" icon={BarChart3}/></div>{show&&<section className="panel form-panel"><h3>New maintenance record</h3><form className="form-grid" onSubmit={submit}><label>Road segment<select required value={form.road_id} onChange={e=>setForm({...form,road_id:e.target.value})}><option value="">Select a road</option>{roads.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</select></label><label>Repair type<input value={form.repair_type} onChange={e=>setForm({...form,repair_type:e.target.value})} required/></label><label>Department<input value={form.department} onChange={e=>setForm({...form,department:e.target.value})}/></label><label>Contractor<input value={form.contractor} onChange={e=>setForm({...form,contractor:e.target.value})}/></label><label>Cost (PKR)<input type="number" min="0" value={form.cost_pkr} onChange={e=>setForm({...form,cost_pkr:e.target.value})}/></label><label>Before score<input type="number" min="0" max="100" value={form.before_score} onChange={e=>setForm({...form,before_score:e.target.value})}/></label><label>After score<input type="number" min="0" max="100" value={form.after_score} onChange={e=>setForm({...form,after_score:e.target.value})}/></label><label className="span-2">Notes<textarea rows="2" value={form.notes} onChange={e=>setForm({...form,notes:e.target.value})}/></label><div className="form-actions span-2"><button type="button" className="btn soft" onClick={()=>setShow(false)}>Cancel</button><button className="btn primary" disabled={busy}>{busy?'Saving…':'Save repair'}</button></div></form></section>}<section className="panel"><div className="panel-head"><div><h3>Repair history</h3><p>Every seeded repair record is labelled as simulated.</p></div></div><Table columns={[{key:'road_name',label:'Road segment'},{key:'repair_type',label:'Repair type'},{key:'department',label:'Department'},{key:'contractor',label:'Contractor'},{key:'cost_pkr',label:'Cost',render:r=>`₨ ${money(r.cost_pkr)}`},{key:'before_score',label:'Before',render:r=><Score score={r.before_score}/>},{key:'after_score',label:'After',render:r=>r.after_score==null?'Not measured':<Score score={r.after_score}/>},{key:'repaired_at',label:'Date',render:r=>date(r.repaired_at)},{key:'simulated',label:'Source',render:r=><Badge tone={r.simulated?'warning':'success'}>{r.simulated?'Simulated':'Recorded'}</Badge>},{key:'actions',label:'Map',render:r=><div className="row-actions"><button onClick={()=>{const road=roads.find(x=>x.id===r.road_id);if(road)onRoadSelect?.(road);else onNotify('The road linked to this repair is not in the current map graph.',true)}}>View road</button></div>}]} rows={repairs}/></section></div>;
}

function IgnorePage({rules,refresh,onNotify,canManage,graph}) {
  const [form,setForm]=useState({latitude:'24.8615',longitude:'67.0099',radius_m:30,category:'Vibration anomaly',reason:'Recurring vibration at known crossing; needs field review.',expires_at:''});
  const [busy,setBusy]=useState(false);
  function chooseLocation(latitude,longitude){setForm(prev=>({...prev,latitude:latitude.toFixed(6),longitude:longitude.toFixed(6)}));}
  async function submit(e){
    e.preventDefault(); setBusy(true);
    try {
      await api('/ignore-rules',{method:'POST',body:JSON.stringify({...form,latitude:Number(form.latitude),longitude:Number(form.longitude),radius_m:Number(form.radius_m),expires_at:form.expires_at?new Date(form.expires_at).toISOString():null})});
      onNotify('Location-specific exclusion created'); refresh();
    } catch(e) { onNotify(e.message,true); }
    finally { setBusy(false); }
  }
  async function disable(r){
    try { await api(`/ignore-rules/${r.id}`,{method:'DELETE'}); refresh(); onNotify('Exclusion deactivated'); }
    catch(e) { onNotify(e.message,true); }
  }
  return <div className="page-stack">
    <SectionTitle eyebrow="FALSE-POSITIVE CONTROL" title="Location-specific ignore system" subtitle="Choose a precise point on the map, set a radius and suppress only the selected categories. Raw observations are never deleted."/>
    <div className="notice-bar"><MapPin size={17}/><div><b>Pin the exact location:</b> Click anywhere on the map below. The latitude and longitude fields update automatically. The circle shows the radius that this rule will cover.</div></div>
    <div className="content-grid ignore-layout">
      <section className="panel">
        <div className="eyebrow">LOCATION VIEW & PIN PICKER</div><h3>Choose the exact point on the map</h3>
        <IgnoreMapPicker graph={graph} rules={rules} latitude={form.latitude} longitude={form.longitude} radius={form.radius_m} onPick={chooseLocation}/>
        {canManage ? <>
          <div className="eyebrow" style={{marginTop:18}}>CREATE EXCLUSION</div><h3>Rule details</h3>
          <form className="stack-form" onSubmit={submit}>
            <label>Detection category<select value={form.category} onChange={e=>setForm({...form,category:e.target.value})}>{['Vibration anomaly','Pothole','Longitudinal crack','Transverse crack','Alligator cracking','Raised manhole','Speed breaker','Railway crossing','All'].map(x=><option key={x}>{x}</option>)}</select></label>
            <div className="form-grid"><label>Latitude<input type="number" step="any" value={form.latitude} onChange={e=>setForm({...form,latitude:e.target.value})} required/></label><label>Longitude<input type="number" step="any" value={form.longitude} onChange={e=>setForm({...form,longitude:e.target.value})} required/></label></div>
            <label>Radius (metres)<input type="number" min="1" max="5000" value={form.radius_m} onChange={e=>setForm({...form,radius_m:e.target.value})}/></label>
            <label>Reason<textarea rows="3" value={form.reason} onChange={e=>setForm({...form,reason:e.target.value})} required/></label>
            <label>Expiry (optional)<input type="datetime-local" value={form.expires_at} onChange={e=>setForm({...form,expires_at:e.target.value})}/></label>
            <button className="btn primary wide" disabled={busy}>{busy?'Saving…':'Create location rule'} <MapPin size={15}/></button>
          </form>
          <div className="privacy-note"><Shield size={15}/> Rules affect matching categories only. Expiry is checked during future observations. They do not delete records or prove an event was false.</div>
        </> : <><h3>Review location exclusions</h3><p className="muted-text">You can review active exclusions. Only officials and super administrators can create or deactivate rules.</p></>}
      </section>
      <section className="panel">
        <div className="panel-head"><div><h3>Active and past exclusions</h3><p>Audit who created each rule, the reason and the active state.</p></div><Badge tone="info">{rules.filter(r=>r.active).length} active</Badge></div>
        <div className="rule-list">{rules.length?rules.map(r=><div className="rule-item" key={r.id}><div className="rule-icon"><SlidersHorizontal size={18}/></div><div className="rule-info"><div className="rule-title"><b>{r.category}</b><Badge tone={r.active?'success':'muted'}>{r.active?'Active':'Inactive'}</Badge></div><p>{r.reason}</p><span>{r.radius_m} m radius • {r.latitude.toFixed(5)}, {r.longitude.toFixed(5)}</span><small>Created by {r.created_by} • Expires {date(r.expires_at)}</small><button className="text-btn" type="button" onClick={()=>chooseLocation(r.latitude,r.longitude)}>Show this point on map <MapPin size={13}/></button></div>{canManage&&r.active&&<button className="icon-btn danger" onClick={()=>disable(r)} title="Deactivate"><X size={16}/></button>}</div>):<Empty title="No ignore rules" text="Add a rule only for a known and documented recurring false positive."/>}</div>
      </section>
    </div>
  </div>;
}

function SurveyCoveragePage({coverage,refresh,onRoadSelect,roads=[]}) {
  const items=coverage?.segments||[];
  const needing=items.filter(x=>x.observation_count<2||x.status==='Insufficient data'||!x.last_surveyed);
  return <div className="page-stack"><SectionTitle eyebrow="FIELD SURVEY COVERAGE" title="Survey coverage" subtitle="Track which mapped road segments have enough observations for a basic condition assessment." action={<button className="btn soft" onClick={refresh}><RefreshCw size={15}/> Refresh</button>}/><div className="stats-grid four"><StatCard label="Mapped segments" value={coverage?.total_segments??'—'} note="Road segments in the current database" icon={GitBranch}/><StatCard label="With observations" value={coverage?.segments_with_observations??'—'} note="At least one recorded reading" icon={Activity}/><StatCard label="Sufficiently surveyed" value={coverage?.sufficiently_surveyed??'—'} note="At least two observations" icon={CheckCircle2}/><StatCard label="Survey coverage" value={coverage?.coverage_percent??'—'} suffix="%" note="Sufficient segments / all segments" icon={MapPin}/></div><section className="panel"><div className="panel-head"><div><h3>Coverage completeness</h3><p>{coverage?.methodology}</p></div><Badge tone={Number(coverage?.coverage_percent||0)>=70?'success':'warning'}>{coverage?.coverage_percent??0}% covered</Badge></div><div className="coverage-track"><i style={{width:`${Math.max(0,Math.min(100,Number(coverage?.coverage_percent||0)))}%`}}/></div><div className="coverage-legend"><span><i className="coverage-good"/> Sufficient evidence</span><span><i className="coverage-gap"/> Needs more survey data</span><b>{coverage?.insufficient_data??0} segments need more observations</b></div></section><section className="panel"><div className="panel-head"><div><h3>Survey gaps and stale roads</h3><p>Mapped geometry is not proof that a road has been surveyed.</p></div><Badge tone="warning">{needing.length} need attention</Badge></div><Table columns={[{key:'name',label:'Road segment'},{key:'status',label:'Condition status',render:r=><Badge tone="warning">{r.status}</Badge>},{key:'observation_count',label:'Observations'},{key:'confidence',label:'Confidence',render:r=>`${Math.round((r.confidence||0)*100)}%`},{key:'last_surveyed',label:'Last survey',render:r=>date(r.last_surveyed)},{key:'source',label:'Source'},{key:'actions',label:'Map',render:r=><div className="row-actions"><button onClick={()=>{const road=roads.find(x=>x.id===r.id);if(road)onRoadSelect?.(road)}}>View area</button></div>}]} rows={needing} emptyText="Every mapped segment currently has enough observations."/></section></div>;
}

function MaintenancePage({maintenance,refresh,onRoadSelect,roads=[]}) {
  const rows=maintenance?.items||[];
  const ranked=rows.filter(x=>x.risk_score!==null);
  const critical=ranked.filter(x=>x.priority==='Critical').length;
  const high=ranked.filter(x=>x.priority==='High').length;
  return <div className="page-stack"><SectionTitle eyebrow="PREDICTIVE MAINTENANCE" title="Maintenance outlook" subtitle="A transparent triage plan based on recorded condition, trend and survey age—not an unvalidated machine-learning prediction." action={<button className="btn soft" onClick={refresh}><RefreshCw size={15}/> Refresh</button>}/><div className="notice-bar warning"><AlertTriangle size={17}/><div><b>Heuristic planning only.</b> This prototype does not predict remaining road life. Rows without enough survey data are sent for baseline inspection instead of being assigned a made-up risk score.</div></div><div className="stats-grid three"><StatCard label="Critical review" value={critical} note="Immediate engineering review" icon={AlertTriangle} tone="red"/><StatCard label="High priority" value={high} note="Inspect within 14 days" icon={Clock3} tone="amber"/><StatCard label="Need baseline survey" value={rows.filter(x=>x.risk_score===null).length} note="Insufficient evidence" icon={MapPin} tone="slate"/></div><section className="panel"><div className="panel-head"><div><h3>Recommended inspection queue</h3><p>Risk score = condition deficit (55%) + deterioration trend (up to 25%) + survey age (up to 20%).</p></div><Badge tone="info">{ranked.length} ranked segments</Badge></div><Table columns={[{key:'road_name',label:'Road segment'},{key:'condition_score',label:'Condition',render:r=><Score score={r.condition_score}/>},{key:'status',label:'Band',render:r=><Badge tone={r.status.toLowerCase()}>{r.status}</Badge>},{key:'risk_score',label:'Triage score',render:r=>r.risk_score===null?'Not ranked':<b>{r.risk_score}/100</b>},{key:'priority',label:'Priority',render:r=><Badge tone={r.priority==='Critical'?'critical':r.priority==='High'?'warning':r.priority==='Planned'?'info':'success'}>{r.priority}</Badge>},{key:'recommended_window',label:'Recommended window'},{key:'days_since_survey',label:'Days since survey',render:r=>r.days_since_survey??'—'},{key:'actions',label:'Map',render:r=><div className="row-actions"><button onClick={()=>{const road=roads.find(x=>x.id===r.road_id);if(road)onRoadSelect?.(road)}}>View area</button></div>}]} rows={rows}/></section><div className="method-note"><CircleHelp size={16}/>{maintenance?.methodology}</div></div>;
}

function AnalyticsPage({analytics,refresh,onExport,onRoadSelect,roads=[]}) { const max=Math.max(1,...(analytics?.defect_types||[]).map(x=>x.count)); return <div className="page-stack"><SectionTitle eyebrow="REPORTS & ANALYTICS" title="Network performance" subtitle="Understand current records, source mix and maintenance priorities." action={<button className="btn soft" onClick={refresh}><RefreshCw size={15}/> Refresh</button>}/><div className="analytics-grid"><section className="panel"><div className="panel-head"><div><h3>Road condition distribution</h3><p>Segments by current score band</p></div></div><div className="bar-chart">{(analytics?.condition_bands||[]).map(x=><div className="bar-row" key={x.name}><span>{x.name}</span><div className="bar-track"><i style={{width:`${Math.max(2,x.count/Math.max(1,(analytics?.condition_bands||[]).reduce((s,a)=>s+a.count,0))*100)}%`,background:statusColor(x.name)}}/></div><b>{x.count}</b></div>)}</div></section><section className="panel"><div className="panel-head"><div><h3>Defect category mix</h3><p>Record counts by classification</p></div></div>{analytics?.defect_types?.length?<div className="bar-chart">{analytics.defect_types.map(x=><div className="bar-row" key={x.name}><span title={x.name}>{x.name}</span><div className="bar-track"><i style={{width:`${x.count/max*100}%`}}/></div><b>{x.count}</b></div>)}</div>:<Empty/>}</section></div><section className="panel"><div className="panel-head"><div><h3>Maintenance priority queue</h3><p>Transparent triage score — validate weights with road engineers before use.</p></div></div><Table columns={[{key:'road_name',label:'Road segment'},{key:'condition_score',label:'Condition',render:r=><Score score={r.condition_score}/>},{key:'status',label:'Condition band',render:r=><Badge tone={r.status.toLowerCase()}>{r.status}</Badge>},{key:'priority_score',label:'Triage priority',render:r=><b>{r.priority_score}</b>},{key:'actions',label:'Map',render:r=><button className="text-btn" onClick={()=>{const road=roads.find(x=>x.id===r.road_id);if(road)onRoadSelect?.(road)}}>View on map <MapPin size={13}/></button>}]} rows={analytics?.priority_roads||[]}/><div className="method-note"><CircleHelp size={16}/>{analytics?.methodology}</div></section><section className="panel"><div className="panel-head"><div><h3>Roads waiting for first surveys</h3><p>These network links are mapped, but do not yet have enough condition evidence for a score.</p></div><Badge tone="warning">{analytics?.survey_needed_roads?.length||0} need survey</Badge></div><Table columns={[{key:'road_name',label:'Road segment'},{key:'status',label:'Status'},{key:'observation_count',label:'Observations'},{key:'confidence',label:'Confidence',render:r=>`${Math.round((r.confidence||0)*100)}%`},{key:'actions',label:'Map',render:r=><button className="text-btn" onClick={()=>{const road=roads.find(x=>x.id===r.road_id);if(road)onRoadSelect?.(road)}}>View on map <MapPin size={13}/></button>}]} rows={analytics?.survey_needed_roads||[]} emptyText="All listed road segments have enough records for a basic score."/></section><section className="panel"><div className="panel-head"><div><h3>Export centre</h3><p>Download database records for analysis and reporting.</p></div></div><div className="export-grid">{[['roads','Road condition register','Segment attributes and scores'],['defects','Defect register','Defect type, status and confidence'],['observations','Sensor observations','Raw accelerometer and GPS fields'],['vibration_windows','Classified vibration windows','Stored predictions, model mode and GPS'],['citizen','Citizen submissions','Public report status and location'],['repairs','Repair history','Cost and before/after condition']].map(x=><div key={x[0]} className="export-item"><div className="export-icon"><FileText size={19}/></div><div><b>{x[1]}</b><span>{x[2]}</span></div><button className="icon-btn" onClick={()=>onExport(x[0])}><ArrowDownToLine size={16}/></button></div>)}</div></section></div>; }

function ReportReader({text}) {
  const sections = [];
  let current = { title: 'Executive summary', paragraphs: [], bullets: [] };
  const flush = () => { if (current.paragraphs.length || current.bullets.length || sections.length===0) sections.push(current); };
  for (const raw of String(text||'').split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const markdownHeading = line.match(/^#{1,3}\s+(.+)$/);
    const boldHeading = line.match(/^\*\*(.{2,90})\*\*:?$/);
    const numberedHeading = line.match(/^\d{1,2}[.)]\s+(.{3,90})$/);
    const simpleHeading = !markdownHeading && !boldHeading && !numberedHeading && line.length<76 && /:$/.test(line);
    if (markdownHeading || boldHeading || numberedHeading || simpleHeading) {
      flush();
      current = { title:(markdownHeading?.[1]||boldHeading?.[1]||numberedHeading?.[1]||line).replace(/:$/,''), paragraphs:[], bullets:[] };
      continue;
    }
    if (/^[-*•]\s+/.test(line)) current.bullets.push(line.replace(/^[-*•]\s+/,''));
    else current.paragraphs.push(line.replace(/^\|\s*/,''));
  }
  flush();
  const inline = value => String(value).split(/(\*\*.*?\*\*)/g).map((part,index)=>part.startsWith('**')&&part.endsWith('**')?<strong key={index}>{part.slice(2,-2)}</strong>:<React.Fragment key={index}>{part}</React.Fragment>);
  return <div className="ai-report-document">{sections.map((section,index)=><section className={`ai-report-section ${index===0?'lead':''}`} key={`${section.title}-${index}`}><div className="ai-report-section-number">{String(index+1).padStart(2,'0')}</div><div className="ai-report-section-body"><h4>{section.title}</h4>{section.paragraphs.map((paragraph,i)=><p key={i}>{inline(paragraph)}</p>)}{section.bullets.length>0&&<ul>{section.bullets.map((item,i)=><li key={i}>{inline(item)}</li>)}</ul>}</div></section>)}</div>;
}

function AICopilot({onNotify,roads=[],onRoadSelect}) {
  const [report,setReport]=useState('');
  const [question,setQuestion]=useState('');
  const [answer,setAnswer]=useState('');
  const [answerModel,setAnswerModel]=useState('');
  const [askBusy,setAskBusy]=useState(false);
  const [reportMode,setReportMode]=useState('');
  const [busy,setBusy]=useState(false);
  const [status,setStatus]=useState(null);
  const [statusBusy,setStatusBusy]=useState(false);
  const [modelTest,setModelTest]=useState(null);
  const [testBusy,setTestBusy]=useState(false);
  const [scopeMode,setScopeMode]=useState('all');
  const [selectedRoadIds,setSelectedRoadIds]=useState([]);
  const [roadSearch,setRoadSearch]=useState('');
  const [roadDropdownOpen,setRoadDropdownOpen]=useState(false);
  const roadDropdownRef=useRef(null);
  const [defectType,setDefectType]=useState('All');
  const [roadStatus,setRoadStatus]=useState('All');
  const [reviewStatus,setReviewStatus]=useState('All');
  const [areaLabel,setAreaLabel]=useState('');
  const [period,setPeriod]=useState('90');
  const [reportFacts,setReportFacts]=useState(null); const [reportProgress,setReportProgress]=useState('');
  const matchingRoads=roads.filter(r=>`${r.name} ${r.from_node} ${r.to_node}`.toLowerCase().includes(roadSearch.trim().toLowerCase()));
  const roadMatches=matchingRoads.slice(0,100);
  useEffect(()=>{
    if(!roadDropdownOpen)return;
    const closeOnOutsideClick=e=>{if(!roadDropdownRef.current?.contains(e.target))setRoadDropdownOpen(false);};
    const closeOnEscape=e=>{if(e.key==='Escape')setRoadDropdownOpen(false);};
    document.addEventListener('mousedown',closeOnOutsideClick);
    document.addEventListener('keydown',closeOnEscape);
    return()=>{document.removeEventListener('mousedown',closeOnOutsideClick);document.removeEventListener('keydown',closeOnEscape);};
  },[roadDropdownOpen]);
  async function refreshStatus(){
    setStatusBusy(true);
    try{setStatus(await api('/llm/status'));}
    catch(e){setStatus({available:false,configured:false,message:e.message});}
    finally{setStatusBusy(false);}
  }
  useEffect(()=>{refreshStatus()},[]);
  async function testModel(){
    setTestBusy(true);setModelTest(null);
    try{const result=await api('/llm/test',{method:'POST'});setModelTest({ok:true,message:result.message||'The selected model generated a test reply.',reply:result.reply,model:result.model});onNotify('Ollama generated a live test response.');}
    catch(e){setModelTest({ok:false,message:e.message});onNotify(`Ollama test failed: ${e.message}`,true);}
    finally{setTestBusy(false);refreshStatus();}
  }
  function toggleRoad(id){setSelectedRoadIds(prev=>prev.includes(id)?prev.filter(x=>x!==id):[...prev,id]);}
  function selectShownRoads(){setSelectedRoadIds(prev=>Array.from(new Set([...prev,...roadMatches.map(r=>r.id)])));}
  async function askRoadIntel(){
    const prompt=question.trim();
    if(!prompt){onNotify('Enter a question for RoadIntel AI.',true);return;}
    setAskBusy(true);setAnswer('');setAnswerModel('');
    try{
      const result=await api('/llm/ask',{method:'POST',body:JSON.stringify({question:prompt})});
      setAnswer(result.answer||'The model returned an empty answer.');
      setAnswerModel(result.model||'Ollama');
    }catch(e){setAnswer(`The AI request failed: ${e.message}`);setAnswerModel('Request error');onNotify(e.message,true);}
    finally{setAskBusy(false);}
  }
  async function generate(){
    if(scopeMode==='selected'&&!selectedRoadIds.length){onNotify('Select at least one road segment for an area report.',true);return;}
    setBusy(true);
    try{
      setReportProgress('Queueing area report…');
      const r=await submitReportJob('/llm/jobs/area-report',{road_ids:scopeMode==='selected'?selectedRoadIds:[],defect_type:defectType,road_status:roadStatus,review_status:reviewStatus,area_label:areaLabel,days:Number(period)},setReportProgress);
      setReport(r.report||'The report service returned an empty response.');
      setReportMode(r.report_mode||(r.available?'Ollama AI report':'facts-only fallback'));
      setReportFacts(r.facts_used||null);
      if(!r.available)onNotify('Ollama was unavailable. A labelled facts-only area report is shown instead.',true);
    }catch(e){setReport(`## Report could not be generated\n\n${e.message}\n\nCheck the backend log for the exact error.`);setReportMode('Generation error');onNotify(e.message,true)}
    finally{setBusy(false);setReportProgress('');refreshStatus();}
  }
  const modelState=status?.configured?'Ollama ready':status?.available?'Model missing':'Ollama offline';
  const modelTone=status?.configured?'success':'warning';
  const selectedRoads=roads.filter(r=>selectedRoadIds.includes(r.id));
  const selectedNames=selectedRoads.map(r=>r.name);
  return <div className="page-stack copilot-page">
    <section className="copilot-hero">
      <div className="copilot-hero-copy"><div className="copilot-kicker"><Sparkles size={14}/> ROAD INTELLIGENCE STUDIO <span>LOCAL AI</span></div><h1>Make road data<br/><em>make sense.</em></h1><p>Turn inspections, defects, repairs and weather records into a clear briefing for decisions. Select the area, check the evidence, then generate your report.</p><div className="copilot-promise"><span><Shield size={14}/> Private local model</span><span><Database size={14}/> Grounded in project records</span><span><FileText size={14}/> Plain-language reports</span></div></div>
      <div className="copilot-hero-side"><div className="copilot-model-pill"><i className={status?.configured?'is-online':'is-offline'}/><div><small>MODEL CONNECTION</small><b>{status?.model||'Qwen vision model'}</b><span>{status?.configured?'Model installed · test generation below':'Connection needs checking'}</span></div></div><div className="copilot-hero-stat"><div><small>ROAD SEGMENTS</small><b>{roads.length}</b></div><div><small>SELECTED</small><b>{scopeMode==='selected'?selectedRoadIds.length:'All'}</b></div></div><div className="copilot-hero-note">A status check confirms the server and model are installed. Use “Test model” to confirm that it can generate a real answer.</div></div>
    </section>
    <section className="panel ai-question-panel">
      <div className="panel-head"><div><div className="eyebrow">ASK THE LOCAL MODEL</div><h3>Ask RoadIntel AI</h3><p>Ask your own questions about the project, road data, algorithms or general road-safety topics. Project-specific answers use the current MongoDB records.</p></div><Bot size={20}/></div>
      <textarea className="ai-question-input" value={question} onChange={e=>setQuestion(e.target.value)} rows={3} maxLength={4000} placeholder="For example: Which roads need inspection first, and why?" onKeyDown={e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();askRoadIntel();}}}/>
      <div className="ai-question-actions"><span>Ctrl + Enter to send · Up to 4,000 characters</span><button className="btn primary" onClick={askRoadIntel} disabled={askBusy||!question.trim()}>{askBusy?'Thinking…':'Ask AI'} <Sparkles size={15}/></button></div>
      {answer&&<div className="ai-question-answer"><div className="ai-answer-meta"><b>{answerModel==='Request error'?'Request failed':`Answer from ${answerModel}`}</b><button type="button" className="text-btn" onClick={()=>{navigator.clipboard?.writeText(answer).then(()=>onNotify('AI answer copied')).catch(()=>onNotify('Could not access clipboard',true));}}>Copy answer</button></div><ReportReader text={answer}/></div>}
    </section>
    <div className="copilot-workspace">
      <section className="panel copilot-builder ai-config-panel">
        <div className="panel-head"><div><h3>Report scope and filters</h3><p>Choose the area and records to include.</p></div><SlidersHorizontal size={18}/></div>
        <label>Area to analyse<select value={scopeMode} onChange={e=>{setScopeMode(e.target.value);setRoadDropdownOpen(false);}}><option value="all">Entire available road network</option><option value="selected">Only selected road segments</option></select></label><label>Area / locality / junction search<input value={areaLabel} onChange={e=>setAreaLabel(e.target.value)} placeholder="e.g. Gulshan / PECHS / Shahrah-e-Faisal" maxLength={160}/></label><p className="muted-small">This text matches road names and junction names. For an exact boundary, select the road segments below; this demo does not create administrative area polygons automatically.</p>
        {scopeMode==='selected'&&<div className="area-road-select" ref={roadDropdownRef}>
          <button type="button" className={`area-road-trigger ${roadDropdownOpen?'open':''}`} onClick={()=>setRoadDropdownOpen(open=>!open)} aria-expanded={roadDropdownOpen} aria-haspopup="true">
            <span className="area-road-trigger-copy"><b>{selectedRoadIds.length?`${selectedRoadIds.length} road${selectedRoadIds.length===1?'':'s'} selected`:'Choose road segments'}</b><small>{selectedRoadIds.length?'Open to add or remove roads':'Search and select one or more roads'}</small></span><ChevronDown size={17}/>
          </button>
          {roadDropdownOpen&&<div className="area-road-menu">
            <div className="area-road-search"><Search size={15}/><input autoFocus value={roadSearch} onChange={e=>setRoadSearch(e.target.value)} placeholder="Search road name or junction…" aria-label="Search road segments"/></div>
            <div className="area-road-actions"><span>{matchingRoads.length} match{matchingRoads.length===1?'':'es'} · {selectedRoadIds.length} selected</span><div><button className="text-btn" type="button" onClick={selectShownRoads}>Select shown</button><button className="text-btn" type="button" onClick={()=>setSelectedRoadIds([])}>Clear</button></div></div>
            <div className="area-road-list" role="group" aria-label="Road segments">{roadMatches.map(road=><div className={`area-road-row ${selectedRoadIds.includes(road.id)?'selected':''}`} key={road.id}><label className="area-road-checkbox"><input type="checkbox" checked={selectedRoadIds.includes(road.id)} onChange={()=>toggleRoad(road.id)}/><span><b>{road.name}</b><small>{road.status} · {road.length_km.toFixed(1)} km · {road.from_node} → {road.to_node}</small></span><strong>{road.condition_score==null?'—':Math.round(road.condition_score)}</strong></label><button type="button" className="text-btn" title={`Show ${road.name} on map`} onClick={()=>{setRoadDropdownOpen(false);onRoadSelect?.(road);}}><MapPin size={13}/></button></div>)}{!roadMatches.length&&<Empty title="No matching roads" text="Try a shorter road name or junction ID."/>}{matchingRoads.length>roadMatches.length&&<p className="area-road-limit-note">Showing the first 100 matches. Search to narrow the list.</p>}</div>
          </div>}
          {selectedNames.length>0&&<div className="selected-road-chips">{selectedRoads.slice(0,3).map(road=><Badge key={road.id} tone="info">{road.name}</Badge>)}{selectedNames.length>3&&<Badge>+{selectedNames.length-3} more</Badge>}</div>}
        </div>}
        <div className="form-grid report-filter-grid"><label>Road condition band<select value={roadStatus} onChange={e=>setRoadStatus(e.target.value)}>{['All','Good','Fair','Poor','Critical','Insufficient data'].map(v=><option key={v}>{v}</option>)}</select></label><label>Defect review status<select value={reviewStatus} onChange={e=>setReviewStatus(e.target.value)}>{['All','Needs review','Verified','Assigned for repair','Resolved','Rejected','Ignored by location rule','Submitted','Under review'].map(v=><option key={v}>{v}</option>)}</select></label><label>Defect category<select value={defectType} onChange={e=>setDefectType(e.target.value)}>{['All','Pothole','Longitudinal crack','Transverse crack','Alligator cracking','Rough surface','Raised manhole','Road settlement','Uneven road'].map(v=><option key={v}>{v}</option>)}</select></label><label>Incident record period<select value={period} onChange={e=>setPeriod(e.target.value)}><option value="30">Last 30 days</option><option value="90">Last 90 days</option><option value="180">Last 180 days</option><option value="365">Last 365 days</option></select></label></div>
        <div className="model-status-card copilot-model-check"><div className={`status-dot ${status?.configured?'online':'offline'}`}/><div className="copilot-model-copy"><b>{status?.model||'qwen3.5:9b'}</b><span>{status?.configured?'Server reachable · model installed':(status?.message||'Ollama endpoint or model is unavailable')}</span></div><button className="btn soft copilot-test-button" onClick={testModel} disabled={testBusy||!status?.configured}>{testBusy?'Testing…':'Test model'} <Zap size={13}/></button><button className="icon-btn" onClick={refreshStatus} disabled={statusBusy} title="Refresh Ollama connection"><RefreshCw size={15} className={statusBusy?'spin':''}/></button></div>
        {modelTest&&<div className={`copilot-test-result ${modelTest.ok?'success':'failure'}`}><b>{modelTest.ok?'Live generation test passed':'Live generation test failed'}</b><span>{modelTest.message}</span>{modelTest.reply&&<code>{modelTest.reply}</code>}</div>}
        <div className="report-generate-meta"><span><b>{scopeMode==='all'?'Whole road network':`${selectedRoadIds.length} selected road segments`}</b><small>{roadStatus==='All'?'All road conditions':roadStatus} • {defectType==='All'?'All defect categories':defectType} • {reviewStatus==='All'?'All review statuses':reviewStatus} • {period} day incident window • 365-day weather archive</small></span></div>
        <button className="btn primary wide" onClick={generate} disabled={busy||(scopeMode==='selected'&&!selectedRoadIds.length)}>{busy?'Preparing area executive report…':'Generate area executive report'} <Sparkles size={15}/></button>{busy&&<div className="report-job-progress" role="status">{reportProgress||'The report is being prepared in the background. You can keep this page open.'}</div>}
        <p className="muted-small">Weather is supplied by Open-Meteo. The report can include its previous 365 days of monthly temperature and rainfall patterns, plus a 7-day forecast. Weather history is reanalysis, not a street-level station reading. <a href="https://open-meteo.com/" target="_blank" rel="noreferrer">Open-Meteo.com</a>.</p>
      </section>
      <section className="panel copilot-output report-output"><div className="panel-head"><div><div className="eyebrow">REPORT DOCUMENT</div><h3>Area intelligence briefing</h3><p>Readable executive summary with supporting detail and limitations. Scope and selected filters are included in the source facts.</p></div>{reportMode&&<Badge tone={reportMode==='Ollama AI report'?'success':'warning'}>{reportMode}</Badge>}</div>
        {report?<><div className="copilot-report-tools"><span><CheckCircle2 size={14}/> Report ready · {reportMode||'Report generated'}</span><button type="button" className="text-btn" onClick={()=>{navigator.clipboard?.writeText(report).then(()=>onNotify('Report copied to clipboard')).catch(()=>onNotify('Could not access clipboard',true))}}>Copy report <FileText size={13}/></button></div><ReportReader text={report}/>{reportFacts&&<details className="report-facts-details"><summary>View the data used to create this report</summary><pre>{JSON.stringify(reportFacts,null,2)}</pre></details>}</>:<div className="copilot-empty"><div className="copilot-empty-icon"><FileText size={24}/></div><b>Your briefing will appear here</b><span>Choose an area and filters on the left. Your report will explain the road condition, citizen submissions, inspection evidence, weather patterns, repairs and recommended next steps.</span><div className="copilot-empty-steps"><span>01 · Select scope</span><span>02 · Apply filters</span><span>03 · Generate briefing</span></div></div>}
      </section>
    </div>
  </div>;
}

function VisionPage({onNotify}) {
  const [status,setStatus]=useState(null); const [llm,setLlm]=useState(null); const [file,setFile]=useState(null);
  const [result,setResult]=useState(null); const [busy,setBusy]=useState(false);
  const [latitude,setLatitude]=useState('24.8615'); const [longitude,setLongitude]=useState('67.0099');
  const [recordDetections,setRecordDetections]=useState(false); const [previewUrl,setPreviewUrl]=useState(''); const [previewAspect,setPreviewAspect]=useState('16/9');
  useEffect(()=>{api('/vision/status').then(setStatus).catch(()=>setStatus({available:false}));api('/llm/status').then(setLlm).catch(()=>setLlm({available:false}))},[]);
  useEffect(()=>{if(!file){setPreviewUrl('');setPreviewAspect('16/9');return undefined;}let active=true;const url=URL.createObjectURL(file);setPreviewUrl(url);const probe=new Image();probe.onload=()=>{if(active&&probe.naturalWidth&&probe.naturalHeight)setPreviewAspect(`${probe.naturalWidth}/${probe.naturalHeight}`)};probe.src=url;return ()=>{active=false;URL.revokeObjectURL(url)}},[file]);
  async function run(endpoint){
    if(!file)return;
    if(endpoint==='/vision/predict'&&recordDetections&&(!latitude.trim()||!longitude.trim()||!Number.isFinite(Number(latitude))||!Number.isFinite(Number(longitude)))){onNotify('Enter valid latitude and longitude before saving detections.',true);return;}
    setBusy(true);setResult(null);
    try{
      const form=new FormData();form.append('file',file);
      if(endpoint==='/vision/predict'){
        if(recordDetections){form.append('latitude',latitude);form.append('longitude',longitude);form.append('record_detections','true')}
      }
      const data=await api(endpoint,{method:'POST',body:form});setResult(data);
      if(data.recorded_defects?.length){onNotify(`${data.recorded_defects.length} AI suggestion(s) added to the review queue`)}
      else if(data.warning)onNotify(data.warning);
    }catch(e){onNotify(e.message,true)}finally{setBusy(false)}
  }
  const canRunDetector=!!status?.available;
  const bounds=(result?.detections||[]).map((d,i)=>{
    const [x1,y1,x2,y2]=d.xyxy||[];const w=result.image_width||1;const h=result.image_height||1;
    return {...d,i,left:100*x1/w,top:100*y1/h,width:100*(x2-x1)/w,height:100*(y2-y1)/h};
  });
  return <div className="page-stack">
    <SectionTitle eyebrow="COMPUTER VISION" title="Road damage image lab" subtitle="Run a specialist object detector when trained weights are installed, or ask Ollama's vision model for a cautious visual review." action={<Badge tone={canRunDetector||llm?.configured?'success':'warning'}>{canRunDetector?'YOLO detector ready':llm?.configured?'Ollama vision ready':'Vision model not ready'}</Badge>}/>
    <div className="content-grid vision-grid">
      <section className="panel">
        <div className="vision-drop"><div className="vision-icon"><FileImage size={28}/></div><h3>Upload a road photograph</h3><p>JPEG, PNG or WebP • Maximum 12 MB</p>
          <input type="file" accept="image/jpeg,image/png,image/webp" onChange={e=>{setFile(e.target.files?.[0]||null);setResult(null)}}/>
          {file&&<span className="file-name">{file.name} • {(file.size/1024/1024).toFixed(2)} MB</span>}
          {previewUrl&&<div className="vision-image-preview" style={{aspectRatio:result?.image_width&&result?.image_height?`${result.image_width}/${result.image_height}`:previewAspect}}><img src={previewUrl} alt="Road photo uploaded for AI review"/>{bounds.map(d=><div key={d.i} className="bbox-overlay" style={{left:`${d.left}%`,top:`${d.top}%`,width:`${d.width}%`,height:`${d.height}%`}}><span className="bbox-label">{d.class} · {Math.round(d.confidence*100)}%</span></div>)}</div>}
          <div className="form-grid vision-location"><label>Latitude (for saving AI detections)<input type="number" step="any" value={latitude} onChange={e=>setLatitude(e.target.value)}/></label><label>Longitude<input type="number" step="any" value={longitude} onChange={e=>setLongitude(e.target.value)}/></label></div>
          <label className="checkline"><input type="checkbox" checked={recordDetections} onChange={e=>setRecordDetections(e.target.checked)}/> Save YOLO detections to the defect review queue (not auto-verified)</label>
          <div className="vision-actions"><button className="btn primary" disabled={!file||busy||!canRunDetector} onClick={()=>run('/vision/predict')}>{busy?'Running…':'Run YOLO detector'} <Zap size={15}/></button><button className="btn soft" disabled={!file||busy||!llm?.configured} onClick={()=>run('/llm/image-review')}>{busy?'Reviewing…':'Review with Ollama vision'} <Sparkles size={15}/></button></div>
        </div>
        <div className="privacy-note"><Shield size={15}/> AI detections are suggestions. A qualified field inspector must verify the location, defect type and severity.</div>
      </section>
      <section className="panel">
        <div className="panel-head"><div><h3>Model readiness</h3><p>Image understanding and object detection are separate capabilities.</p></div></div>
        <div className="system-details"><div><span>YOLO weights</span><b>{status?.available?'Found':'Not installed'}</b></div><div><span>Ollama endpoint</span><b>{llm?.available?'Reachable':'Not reachable'}</b></div><div><span>Vision-language model</span><b>{llm?.configured?llm.model:'Not configured / installed'}</b></div><div><span>Bounding-box overlay</span><b>{status?.available?'Available':'Requires trained YOLO weights'}</b></div></div>
        {result?<div className="vision-result">
          {result.detections?<><b>{result.count} detections</b><p>{result.warning}</p>{result.detections.map((d,i)=><div key={i}><span>{d.class}</span><b>{Math.round(d.confidence*100)}%</b></div>)}{result.recorded_defects?.length>0&&<div className="recorded-ai"><b>{result.recorded_defects.length} saved for review</b>{result.recorded_defects.map(d=><small key={d.id}>#{d.id} · {d.defect_type} · {d.status}</small>)}</div>}</>:<><b>Ollama visual review</b><p>{result.warning}</p><div className="report-text">{result.review}</div></>}
        </div>:<div className="callout-warning"><AlertTriangle size={17}/><div><b>{status?.available?'YOLO weights are available.':'No trained road-damage detector is installed.'}</b><p>{status?.message||'Set YOLO_MODEL_PATH to an authorised model. Qwen vision can describe an image, but it is not a calibrated detector.'}</p></div></div>}
      </section>
    </div>
    <section className="panel"><div className="panel-head"><div><h3>Open-source detector reference</h3><p>Review the model and its licence before reuse or distribution.</p></div><a className="text-btn" href="https://github.com/ethical0101/RDD-YOLO" target="_blank" rel="noreferrer">RDD-YOLO on GitHub <ArrowRight size={14}/></a></div><p className="muted-text">RDD-YOLO publishes a road-damage detection system and pretrained model files. This project can optionally download its checkpoints from upstream, without copying its application source into this repository. Its AGPL-3.0 licence and model terms must be reviewed before redistribution or deployment.</p></section>
  </div>;
}

function RootCausePage({data,onNavigate}) { return <div className="page-stack"><SectionTitle eyebrow="CONTEXTUAL INTELLIGENCE" title="Possible deterioration factors" subtitle="Show what evidence is available, what is missing and what cannot be concluded." action={<button className="btn soft" onClick={()=>onNavigate?.('map')}><Map size={15}/> Open evidence map</button>}/> <div className="notice-bar warning"><AlertTriangle size={17}/><div><b>Correlation is not causation.</b> A nearby utility line or recent rain does not prove it caused a road defect. Verified time-series and engineering evidence are needed.</div></div><div className="factor-grid">{(data?.possible_factors||[]).map((f,i)=><div className="factor-card" key={f.factor}><div className="factor-top"><div className="factor-icon"><GitBranch size={18}/></div><Badge tone="warning">{f.confidence}</Badge></div><h3>{f.factor}</h3><p>{f.evidence}</p><span>Evidence status: not a causal finding</span></div>)}</div><section className="panel"><h3>Data needed for stronger analysis</h3><div className="need-grid">{['Historical rainfall / water logging','Verified pipeline and sewer maps','Excavation permits and work dates','Traffic volume by road segment','Road age and construction material','Repair work orders and inspection dates'].map(x=><div key={x}><CircleHelp size={16}/>{x}</div>)}</div></section></div>; }

function SystemPage({graph,health,onNotify,refresh,user}) {
  const [busy,setBusy]=useState(false); const [users,setUsers]=useState([]); const [logs,setLogs]=useState([]);
  async function loadAdminData(){
    try{const [u,a]=await Promise.all([api('/admin/users'),api('/audit-logs?limit=150')]);setUsers(u);setLogs(a)}
    catch(e){onNotify(e.message,true)}
  }
  useEffect(()=>{if(user?.role==='super_admin')loadAdminData()},[user?.role]);
  async function setRole(u,role){
    try{await api(`/admin/users/${u.id}/role`,{method:'PATCH',body:JSON.stringify({role})});setUsers(prev=>prev.map(x=>x.id===u.id?{...x,role}:x));onNotify(`Updated ${u.email} role to ${role}`);loadAdminData()}
    catch(e){onNotify(e.message,true)}
  }
  async function toggleActive(u){
    try{await api(`/admin/users/${u.id}/active?active=${!u.active}`,{method:'PATCH'});setUsers(prev=>prev.map(x=>x.id===u.id?{...x,active:!u.active}:x));onNotify(`Account ${!u.active?'activated':'disabled'}`);loadAdminData()}
    catch(e){onNotify(e.message,true)}
  }
  async function importOSM(){
    if(!confirm('Import Karachi driving streets from OpenStreetMap? This can take time and depends on Overpass availability.'))return;
    setBusy(true);try{const res=await api('/network/import-osm',{method:'POST'});onNotify(`${res.nodes} nodes and ${res.edges} edges imported`);refresh();if(user?.role==='super_admin')loadAdminData()}
    catch(e){onNotify(e.message,true)}finally{setBusy(false)}
  }
  return <div className="page-stack"><SectionTitle eyebrow="PLATFORM & DATA SOURCES" title="System settings" subtitle="Review the service state, data provenance, optional network import, access and audit history."/>
    <div className="stats-grid three"><StatCard label="API service" value={health?.ok?'Online':'Unknown'} note="Backend health endpoint" icon={Activity}/><StatCard label="Network nodes" value={graph?.nodes?.length||0} note={graph?.source||'Unknown source'} icon={Map}/><StatCard label="Road network edges" value={graph?.edges?.length||0} note="Routing graph connections" icon={GitBranch}/></div>
    <section className="panel"><div className="panel-head"><div><h3>Road network source</h3><p>Replace the small teaching graph with a larger OpenStreetMap driving network.</p></div><Badge tone={graph?.source==='OpenStreetMap'?'success':'warning'}>{graph?.source==='OpenStreetMap'?'OpenStreetMap':'Demo graph'}</Badge></div>
      <div className="source-row"><div className="source-logo">OSM</div><div><b>OpenStreetMap + OSMnx</b><p>OpenStreetMap roads are community-contributed mapping data. Import is optional and subject to Overpass availability and usage limits.</p><a href="https://github.com/gboeing/osmnx" target="_blank" rel="noreferrer">OSMnx GitHub <ArrowRight size={13}/></a></div><button className="btn primary" onClick={importOSM} disabled={busy}>{busy?'Importing…':'Import Karachi roads'} <CloudDownload size={15}/></button></div>
    </section>
    <section className="panel"><div className="panel-head"><div><h3>Database and API</h3><p>Application records are stored in MongoDB collections.</p></div><Badge tone="success">{health?.database||'Unknown'}</Badge></div><div className="system-details four"><div><span>API version</span><b>{health?.version||'—'}</b></div><div><span>Database</span><b>{health?.database||'—'}</b></div><div><span>Graph source</span><b>{graph?.source||'—'}</b></div><div><span>API status</span><b>{health?.ok?'Healthy':'Unknown'}</b></div></div></section>
    {user?.role==='super_admin'&&<section className="panel"><div className="panel-head"><div><h3>User access</h3><p>Administrative user records. Citizen information is not exposed here.</p></div>{user?.role==='super_admin'&&<button className="text-btn" onClick={loadAdminData}>Refresh users <RefreshCw size={14}/></button>}</div>
      <Table columns={[{key:'full_name',label:'User'},{key:'email',label:'Email'},{key:'role',label:'Role',render:r=><select value={r.role} disabled={r.id===user.id} onChange={e=>setRole(r,e.target.value)}>{['citizen','analyst','inspector','official'].map(role=><option key={role}>{role}</option>)}</select>},{key:'active',label:'Status',render:r=><Badge tone={r.active?'success':'danger'}>{r.active?'Active':'Disabled'}</Badge>},{key:'created_at',label:'Created',render:r=>date(r.created_at)},{key:'actions',label:'Actions',render:r=><div className="row-actions">{r.id!==user.id&&<button onClick={()=>toggleActive(r)}>{r.active?'Disable':'Activate'}</button>}</div>}]} rows={users}/>
    </section>}
    {user?.role==='super_admin'&&<section className="panel"><div className="panel-head"><div><h3>Administrative audit trail</h3><p>Recent sign-ins, reviews, repairs, sensor simulations, user changes and data imports.</p></div><Badge tone="info">Latest {logs.length}</Badge></div>
      <Table columns={[{key:'created_at',label:'Time',render:r=>date(r.created_at)},{key:'actor_email',label:'Actor'},{key:'action',label:'Action',render:r=><Badge tone="muted">{r.action}</Badge>},{key:'entity_type',label:'Record'},{key:'entity_id',label:'Record ID'},{key:'details',label:'Details',render:r=><span className="audit-details">{JSON.stringify(r.details||{})}</span>}]} rows={logs} emptyText="No administrative actions have been recorded yet."/>
    </section>}
    <section className="panel"><h3>Operational safety notes</h3><div className="need-grid"><div><Shield size={16}/> Change the seeded demo administrator password before deployment.</div><div><Database size={16}/> Use MongoDB Atlas or another managed MongoDB deployment for shared cloud persistence.</div><div><Map size={16}/> Respect OSM attribution and tile usage rules.</div><div><Zap size={16}/> Colab is temporary compute, not production hosting.</div></div></section>
  </div>;
}

const navGroups=[{label:'WORKSPACE',items:[['overview','Overview',Home],['map','Live road map',Map],['howto','How to use',Info],['utility','Utility map layers',Layers3],['routing','Inspection routes',Route]]},{label:'ROAD INTELLIGENCE',items:[['roads','Road segments',GitBranch],['defects','Defect register',AlertTriangle],['devices','Motorcycle fleet',Bike],['citizen','Citizen reports',Users],['repairs','Repair verification',Wrench],['coverage','Survey coverage',MapPin],['maintenance','Maintenance outlook',HardHat]]},{label:'ANALYSIS & CONTROL',items:[['analytics','Analytics & exports',BarChart3],['rootcause','Root-cause context',Activity],['ignore','Ignore system',SlidersHorizontal],['vision','Image detection',FileImage],['copilot','AI copilot',Bot]]},{label:'ADMINISTRATION',items:[['system','System settings',Settings]]}];
const pagesByRole={
  citizen:['overview','map','howto','citizen'],
  analyst:['overview','map','howto','utility','routing','roads','defects','coverage','maintenance','analytics','rootcause','vision','copilot'],
  inspector:['overview','map','howto','utility','routing','roads','defects','devices','citizen','repairs','coverage','maintenance','analytics','rootcause','ignore','vision','copilot'],
  official:['overview','map','howto','utility','routing','roads','defects','devices','citizen','repairs','coverage','maintenance','analytics','rootcause','ignore','vision','copilot','system'],
  super_admin:navGroups.flatMap(group=>group.items.map(item=>item[0]))
};

function App(){
  const [user,setUser]=useState(null); const [page,setPage]=useState('overview'); const [data,setData]=useState(null); const [graph,setGraph]=useState({nodes:[],edges:[]}); const [roads,setRoads]=useState([]); const [defects,setDefects]=useState([]); const [devices,setDevices]=useState([]); const [observations,setObservations]=useState([]); const [windowEvents,setWindowEvents]=useState([]); const [reports,setReports]=useState([]); const [repairs,setRepairs]=useState([]); const [rules,setRules]=useState([]); const [analytics,setAnalytics]=useState(null); const [coverage,setCoverage]=useState(null); const [maintenance,setMaintenance]=useState(null); const [rootCause,setRootCause]=useState(null); const [health,setHealth]=useState(null); const [routeResult,setRouteResult]=useState(null); const [selectedRoad,setSelectedRoad]=useState(null); const [focusTarget,setFocusTarget]=useState(null); const previousPageRef=useRef('overview'); const [layers,setLayers]=useState({roads:true,defects:true,citizens:true,vibrations:true,junctions:false,utilities:true}); const [toast,setToast]=useState(null); const [mobileOpen,setMobileOpen]=useState(false); const [loading,setLoading]=useState(false);
  function notify(message,error=false){setToast({message,error});setTimeout(()=>setToast(null),4400)}
  useEffect(()=>{if(getToken())api('/auth/me').then(setUser).catch(()=>localStorage.removeItem('sri_token'))},[]);
  async function refresh(){if(!getToken())return;setLoading(true);try{const paths=['/summary','/map-data','/roads','/defects','/devices','/sensors/observations','/citizen/reports','/repairs','/ignore-rules','/analytics','/survey/coverage','/maintenance/outlook','/root-cause','/health','/sensors/window-events'];const citizenRestricted=new Set(['/devices','/sensors/observations','/sensors/window-events','/citizen/reports','/repairs','/ignore-rules','/survey/coverage','/maintenance/outlook','/root-cause']);const results=await Promise.all(paths.map(p=>(user?.role==='citizen'&&citizenRestricted.has(p))||(user?.role==='analyst'&&p==='/citizen/reports')?Promise.resolve([]):api(p)));setData(results[0]);setGraph(results[1]);setRoads(results[2]);setDefects(results[3]);setDevices(results[4]);setObservations(results[5]);setReports(results[6]);setRepairs(results[7]);setRules(results[8]);setAnalytics(results[9]);setCoverage(results[10]);setMaintenance(results[11]);setRootCause(results[12]);setHealth(results[13]);setWindowEvents(results[14]);}catch(e){notify(e.message,true)}finally{setLoading(false)}}
  useEffect(()=>{if(user)refresh()},[user]);
  async function simulation(){try{const r=await api('/sensors/simulate?count=30',{method:'POST'});notify(`Created ${r.created} simulated readings; ${r.anomalies} flagged for review`);refresh()}catch(e){notify(e.message,true)}}
  async function exportData(kind){try{const response=await fetch(API+`/reports/export?kind=${kind}`,{headers:{Authorization:`Bearer ${getToken()}`}});if(!response.ok)throw new Error('Could not export data');const blob=await response.blob();const url=URL.createObjectURL(blob);const a=document.createElement('a');a.href=url;a.download=`smartroad-${kind}.csv`;a.click();URL.revokeObjectURL(url);notify(`${kind} CSV exported`)}catch(e){notify(e.message,true)}}
  function go(p){
    if(p==='map'||p==='roads'){
      if(page!=='map'&&page!=='roads') previousPageRef.current=page;
    } else {
      previousPageRef.current=p;
    }
    setPage(p);setMobileOpen(false);
  }
  function focusOnMap(kind,item){
    const record=item?.data||item;
    if(!record)return;
    if(page!=='map'&&page!=='roads') previousPageRef.current=page;
    if(kind==='road') setSelectedRoad(record);
    setFocusTarget({kind,data:record,nonce:Date.now()});
    setPage('map');setMobileOpen(false);
    const label=kind==='road'?record.name:kind==='defect'?`${record.defect_type} #${record.id}`:kind==='citizen'?`Citizen report #${record.id}`:'Map feature';
    notify(`Highlighted ${label} on the map`);
  }
  function exitMap(){const target=previousPageRef.current;setPage(target==='map'||target==='roads'?'overview':target);setFocusTarget(null);setMobileOpen(false)}
  function selectRoad(road){focusOnMap('road',road)}
  function selectDefect(defect){focusOnMap('defect',defect)}
  function selectCitizen(report){focusOnMap('citizen',report)}
  function logout(){localStorage.removeItem('sri_token');setUser(null);setData(null)}
  if(!user)return <Login onLogin={setUser}/>;
  const pageNames={overview:'Overview',map:'Live road map',howto:'How to use',utility:'Utility map layers',routing:'Inspection route planner',roads:'Road segments',defects:'Defect register',devices:'Motorcycle fleet',citizen:'Citizen reports',repairs:'Repair verification',coverage:'Survey coverage',maintenance:'Maintenance outlook',analytics:'Analytics & exports',rootcause:'Root-cause context',ignore:'Ignore system',vision:'Image detection',copilot:'AI copilot',system:'System settings'};
  const sensorEvents=[...windowEvents,...observations.map(o=>({...o,created_at:o.observed_at,mode:'single-sample'}))];
  const pageProps={graph,roads,defects,reports,windowEvents,sensorEvents,routeResult,selectedRoad,focusTarget,onRoadSelect:selectRoad,onDefectSelect:selectDefect,onCitizenSelect:selectCitizen,layers,setLayers,refresh};
  return <div className="app-shell"><aside className={`sidebar ${mobileOpen?'open':''} ${page==='map'?'map-hidden-sidebar':''}`}><div className="brand"><div className="brand-mark"><Activity size={20}/></div><div><b>ROAD<span>INTEL</span></b><small>KARACHI INFRASTRUCTURE</small></div><button className="sidebar-close" onClick={()=>setMobileOpen(false)}><X size={17}/></button></div><div className="workspace-badge"><span className="live-dot"/> CITY OPERATIONS <small>DEMO ENVIRONMENT</small></div><nav>{navGroups.map(g=>({...g,items:g.items.filter(item=>(pagesByRole[user.role]||pagesByRole.citizen).includes(item[0]))})).filter(g=>g.items.length>0).map(g=><div key={g.label} className="nav-group"><div className="nav-caption">{g.label}</div>{g.items.map(([id,label,Icon])=><button key={id} className={`nav-item ${page===id?'active':''}`} onClick={()=>go(id)}><Icon size={17}/><span>{label}</span>{id==='defects'&&data?.open_defects>0&&<small className="nav-count">{data.open_defects}</small>}</button>)}</div>)}</nav><div className="sidebar-bottom"><div className="side-status"><span className="live-dot"/> API {health?.ok?'CONNECTED':'CONNECTING'}</div><div className="user-mini"><div className="avatar">{user.full_name?.split(' ').map(x=>x[0]).join('').slice(0,2)||'AD'}</div><div><b>{user.full_name}</b><small>{user.role?.replace('_',' ')}</small></div><button onClick={logout} title="Sign out"><LogOut size={16}/></button></div></div></aside><main className={`main-area ${page==='map'?'map-main-area':''}`}><header className={`topbar ${page==='map'?'map-hidden-topbar':''}`}><button className="mobile-menu" onClick={()=>setMobileOpen(true)}><Menu size={19}/></button><div className="breadcrumbs"><span>ROAD INTELLIGENCE</span><ChevronRight size={13}/><b>{pageNames[page]}</b></div><div className="top-actions"><div className="api-state"><i className={health?.ok?'ok':''}/>{health?.ok?'System healthy':'Connecting'}</div><button className="icon-btn" title="Refresh all data" onClick={refresh}><RefreshCw size={16} className={loading?'spin':''}/></button><div className="top-avatar">{user.full_name?.slice(0,1)||'A'}</div></div></header><div className={`page-container ${page==='map'?'map-page-container':''}`}>
    {page==='overview'&&<Overview user={user} data={data} graph={graph} roads={roads} defects={defects} reports={reports} sensorEvents={sensorEvents} onCitizenSelect={selectCitizen} routeResult={routeResult} onRoadSelect={selectRoad} selectedRoad={selectedRoad} onDefectSelect={selectDefect} layers={layers} setLayers={setLayers} refresh={refresh} runSimulation={simulation} onNavigate={go}/>}
    {page==='map'&&<RoadMapPage {...pageProps} onNavigate={go} onExit={exitMap} backLabel={pageNames[previousPageRef.current]||'previous page'}/>}
    {page==='howto'&&<HowToPage onNavigate={go}/>}
    {page==='utility'&&<UtilityLayersPage layers={graph?.infrastructure_layers||[]} refresh={refresh} onNotify={notify}/>}
    {page==='routing'&&<RoutingPage graph={graph} routeResult={routeResult} setRouteResult={setRouteResult} onNotify={notify}/>}
    {page==='roads'&&<RoadMapPage {...pageProps} onNavigate={go} onExit={exitMap} backLabel={pageNames[previousPageRef.current]||'previous page'}/>}
    {page==='defects'&&<DefectsPage user={user} defects={defects} roads={roads} refresh={refresh} onNotify={notify} onDefectSelect={selectDefect}/>}
    {page==='devices'&&<DevicesPage user={user} devices={devices} observations={observations} windowEvents={windowEvents} runSimulation={simulation} refresh={refresh} onNotify={notify} onSensorMap={record=>focusOnMap('sensor',record)}/>}
    {page==='citizen'&&<CitizenPage user={user} reports={reports} refresh={refresh} onNotify={notify} onReportMap={selectCitizen} graph={graph}/>}
    {page==='repairs'&&<RepairsPage roads={roads} repairs={repairs} refresh={refresh} onNotify={notify} onRoadSelect={selectRoad}/>}
    {page==='coverage'&&<SurveyCoveragePage coverage={coverage} refresh={refresh} roads={roads} onRoadSelect={selectRoad}/>}
    {page==='maintenance'&&<MaintenancePage maintenance={maintenance} refresh={refresh} roads={roads} onRoadSelect={selectRoad}/>}
    {page==='ignore'&&<IgnorePage rules={rules} refresh={refresh} onNotify={notify} graph={graph} canManage={['super_admin','official'].includes(user.role)}/>}
    {page==='analytics'&&<AnalyticsPage analytics={analytics} refresh={refresh} onExport={exportData} roads={roads} onRoadSelect={selectRoad}/>}
    {page==='copilot'&&<AICopilot onNotify={notify} roads={roads} onRoadSelect={selectRoad}/>}
    {page==='vision'&&<VisionPage onNotify={notify}/>}
    {page==='rootcause'&&<RootCausePage data={rootCause} onNavigate={go}/>}
    {page==='system'&&['super_admin','official'].includes(user.role)&&<SystemPage user={user} graph={graph} health={health} onNotify={notify} refresh={refresh}/>}
    <footer className="app-footer"><span>SMART ROAD INTELLIGENCE SYSTEM</span><span>PHASE 1 FOUNDATION • KARACHI, PAKISTAN</span><span>© 2026 • PROTOTYPE</span></footer>
  </div></main>{toast&&<div className={`toast ${toast.error?'error':''}`}>{toast.error?<AlertTriangle size={17}/>:<CheckCircle2 size={17}/>}<span>{toast.message}</span><button onClick={()=>setToast(null)}><X size={15}/></button></div>}{selectedRoad&&page!=='map'&&<div className="detail-drawer"><div className="drawer-head"><div><div className="eyebrow">SELECTED ROAD SEGMENT</div><h3>{selectedRoad.name}</h3></div><button className="icon-btn" onClick={()=>setSelectedRoad(null)}><X size={16}/></button></div><div className="drawer-score"><Score score={selectedRoad.condition_score}/><Badge tone={selectedRoad.status.toLowerCase()}>{selectedRoad.status}</Badge></div><div className="drawer-stats"><div><b>{selectedRoad.length_km.toFixed(1)} km</b><span>Length</span></div><div><b>{selectedRoad.observation_count}</b><span>Observations</span></div><div><b>{Math.round(selectedRoad.confidence*100)}%</b><span>Confidence</span></div></div><p>From {selectedRoad.from_node} to {selectedRoad.to_node}</p><p>Last surveyed: {date(selectedRoad.last_surveyed)}</p><p className="muted-small">{selectedRoad.simulated?'This is a synthetic demonstration road record.':'Recorded road segment.'}</p><button className="btn primary wide" onClick={()=>{setPage('roads');setSelectedRoad(null)}}>Open road register <ArrowRight size={14}/></button></div>}{mobileOpen&&<div className="mobile-scrim" onClick={()=>setMobileOpen(false)}/>}</div>;
}

createRoot(document.getElementById('root')).render(<App/>);
