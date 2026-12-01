import {useEffect,useState} from "react";
import {api} from "../data/console";

type Place={nom:string;lat:number;lon:number};
type Line={date:string;ciel:string;temp:number;max:number|null;pluie:number|null;vent:number|null};
type Forecast={ville:string;jours:Line[];heures:Line[]};

export function ForecastPanel(){
 const [place,choose]=useState<Place|null>(null),[query,type]=useState(""),[results,show]=useState<Place[]>([]);
 const [weekly,week]=useState(false),[data,set]=useState<Forecast>(),[error,notice]=useState(""),[searchError,warn]=useState("");
 const [searching,search]=useState(false),[retry,refresh]=useState(0);
 useEffect(()=>{
   const abort=new AbortController();
   set(undefined);notice("");
   api<Forecast>("meteo/detail"+(place?"?lat="+place.lat+"&lon="+place.lon:""),{signal:abort.signal})
     .then(d=>{if(!abort.signal.aborted)set(d);}).catch(e=>{if(!abort.signal.aborted)notice(e.message);});
   return ()=>abort.abort();
 },[place,retry]);
 async function lookup(){
   search(true);warn("");show([]);
   try{const places=await api<Place[]>("meteo/villes?q="+encodeURIComponent(query.trim()));show(places);if(!places.length)warn("Aucune ville trouvée.");}
   catch(e){warn((e as Error).message);}finally{search(false);}
 }
 return <div className="forecast"><form onSubmit={e=>{e.preventDefault();void lookup();}}>
   <label>Ville<input required minLength={2} maxLength={100} placeholder="Rechercher une ville dans le monde" value={query} onChange={e=>type(e.target.value)}/></label>
   <button className="outline" disabled={searching}>Rechercher</button></form>
   {searchError&&<p role="status">{searchError}</p>}
   {results.map(p=><button className="outline" key={p.lat+","+p.lon} onClick={()=>{choose(p);show([]);type("");}}>{p.nom}</button>)}
   <header><h3>{place?.nom||data?.ville||"Ville habituelle"}</h3>{place&&<button onClick={()=>choose(null)}>Ville habituelle</button>}</header>
   <div className="forecast-tabs">{["Aujourd’hui","7 jours"].map((name,i)=><button className="outline" key={name} aria-pressed={weekly===!!i} onClick={()=>week(!!i)}>{name}</button>)}</div>
   {error?<p role="status">{error} <button onClick={()=>refresh(n=>n+1)}>Réessayer</button></p>:!data?<p>Chargement des prévisions…</p>:
   <div className="forecast-table"><table><thead><tr><th>{weekly?"Jour":"Heure locale"}</th><th>Ciel</th><th>Temp.</th><th>Pluie</th><th>Vent</th></tr></thead><tbody>
   {(weekly?data.jours:data.heures).map(l=><tr key={l.date}><th>{weekly?new Date(l.date+"T12:00").toLocaleDateString("fr-FR",{weekday:"short",day:"numeric"}):l.date.slice(11,16)}</th><td>{l.ciel}</td><td>{Math.round(l.temp)}°{weekly&&l.max!=null?" / "+Math.round(l.max)+"°":""}</td><td>{l.pluie==null?"—":l.pluie+" %"}</td><td>{l.vent==null?"—":Math.round(l.vent)+" km/h"}</td></tr>)}
   </tbody></table></div>}
 </div>;
}
