/* One-time preference compatibility; credentials are never copied. */
for(const key of Object.keys(localStorage)){
 if(key.startsWith('umay.')&&!key.toLowerCase().includes('key')){
  const target='friday.'+key.slice(5);
  if(localStorage.getItem(target)===null)localStorage.setItem(target,localStorage.getItem(key));
 }
}
