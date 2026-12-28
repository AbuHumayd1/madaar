// A local, authorized outline: one topic per line; optional code then tab then label.
export function parseOutline(text) {
  if (typeof text !== 'string' || text.length > 100000) throw Error('Outline is too large.')
  const lines=text.split(/\r?\n/).map(line=>line.trim()).filter(Boolean)
  if(!lines.length || lines.length>500)throw Error('Enter 1–500 outline topics.')
  const seen=new Set()
  return lines.map((line,index)=>{
    const parts=line.split('\t')
    if(parts.length>2)throw Error('Use one topic or code and topic per line.')
    const code=parts.length===2?parts[0].trim().toUpperCase():'T'+String(index+1).padStart(3,'0')
    const label=parts.at(-1).trim()
    if(!code||code.length>40||!label||label.length>160||seen.has(code))throw Error('Check duplicate codes and topic lengths.')
    seen.add(code)
    return {code,label,local_topic:''}
  })
}
