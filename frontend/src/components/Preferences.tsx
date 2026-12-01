import {useEffect,useState} from "react";
import {DevicesPanel} from "./DevicesPanel";
import {api,live,post} from "../data/console";
type Value=boolean|number|string;
type Field={cle:string;groupe:string;label:string;type:string;valeur:Value;options:(string|number)[]|null};
export function Switch({label,on,disabled,change}:{label:string;on:boolean;disabled:boolean;change:()=>void}){
 return <button className="pref-switch" type="button" role="switch" aria-checked={on} aria-label={label} disabled={disabled} onClick={change}><strong>{label}</strong><span>{on?"Activé":"Désactivé"}</span><i/></button>;
}
export function Preferences({controls,toggle,busy}:{controls:[string,string,boolean][];toggle:(key:string)=>void;busy:boolean}){
 const [fields,set]=useState<Field[]>([]),[pending,lock]=useState(false),[error,notice]=useState("");
 useEffect(()=>{if(live)void api<Field[]>("preferences").then(set).catch(e=>notice(e.message));},[]);
 async function save(f:Field,v:Value){
   lock(true);try{set(await api<Field[]>("preferences",{...post({cle:f.cle,valeur:v}),method:"PUT"}));notice("");}catch(e){notice((e as Error).message);}finally{lock(false);}
 }
 return <div className="preferences">{live&&<DevicesPanel/>}<section className="card"><h2>Commandes du poste</h2>{controls.map(([id,label,on])=><Switch key={id} label={label} on={on} disabled={busy} change={()=>toggle(id)}/>)}</section>
 {error&&<p role="alert">{error}</p>}
 {Array.from(new Set(fields.map(f=>f.groupe))).map(g=><section className="card" key={g}><h2>{g}</h2>{fields.filter(f=>f.groupe===g).map(f=>f.type==="bool"?<Switch key={f.cle} label={f.label} on={!!f.valeur} disabled={pending} change={()=>void save(f,!f.valeur)}/>:<form key={f.cle+String(f.valeur)} className="pref-field" onSubmit={e=>{e.preventDefault();const v=new FormData(e.currentTarget).get("v") as string;void save(f,["integer","number"].includes(f.type)?Number(v):v);}}><label>{f.label}{f.type==="select"?<select name="v" defaultValue={String(f.valeur)}>{f.options?.map(o=><option key={o}>{o}</option>)}</select>:<input name="v" required defaultValue={String(f.valeur)} type={f.type==="integer"?"number":f.type} min={f.options?.[0]} max={f.options?.[1]} step={f.type==="number"?.1:1}/>}</label><button className="outline" disabled={pending}>Appliquer</button></form>)}</section>)}
 <section className="card"><h2>Personnalisation</h2>
 <a className="outline" href="#Vision">Signes de main</a><a className="outline" href="#Voix">Commandes vocales</a><a className="outline" href="#Mémoire">Mémoire de l’assistant</a>
 {live&&<a className="outline" href="/console-classique">Autres outils de la console</a>}</section>
 </div>;
}
