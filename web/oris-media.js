/* Même préférence pour la console React et la console classique. */
window.orisMedia = (() => {
  async function selection() {
    const r = await fetch("/api/peripheriques/selection", {cache:"no-store"});
    if (!r.ok) throw Error("Sélection audio indisponible");
    return r.json();
  }
  async function find(kind, name) {
    const devices = await navigator.mediaDevices.enumerateDevices();
    const norm = s => s.normalize("NFKC").toLocaleLowerCase().trim();
    return devices.find(d => d.kind===kind && d.deviceId!=="default" && d.deviceId!=="communications" &&
      (norm(d.label)===norm(name) || norm(d.label).startsWith(norm(name)+" (")));
  }
  async function microphone() {
    const {microphone,auto}=await selection();
    const base={echoCancellation:true,noiseSuppression:true};
    const get=d=>navigator.mediaDevices.getUserMedia({audio:d?{...base,deviceId:{exact:d.deviceId}}:base});
    if (microphone===auto) return get();
    let device=await find("audioinput",microphone);
    if(device) return get(device).catch(e=>{if(e.name==="OverconstrainedError"||e.name==="NotFoundError")return get();throw e;});
    const initial=await get();
    try {
      device=await find("audioinput",microphone);
      if(!device||initial.getAudioTracks()[0].getSettings().deviceId===device.deviceId)return initial;
      const selected=await get(device);
      initial.getTracks().forEach(t=>t.stop());
      return selected;
    } catch {return initial;}
  }
  async function output(audio) {
    if(typeof audio.setSinkId!=="function")return;
    const {sortie,auto}=await selection();
    if(sortie===auto)return;
    const device=await find("audiooutput",sortie);
    if(device)await audio.setSinkId(device.deviceId);
    else throw Error("Le navigateur ne peut pas identifier la sortie choisie.");
  }
  return {microphone,output};
})();
