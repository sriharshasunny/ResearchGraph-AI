const topics={
  guide:['How it works','From paper to answer','Find a paper or upload a PDF. Index it in your private workspace, then ask a question and inspect the cited passages.',['Discover · OpenAlex and arXiv','Organize · Private collections','Retrieve · Semantic search','Verify · Citations and source passages']],
  workspace:['Workspace','Your private library','Keep your reading list, notes and uploaded papers together. Access is scoped to your account.',['Reading list','Saved papers','Private PDFs']],
  discovery:['Discovery','Follow a research question','Search academic publications and save the papers that matter to your project.',['OpenAlex','arXiv','DOI lookup']],
  graph:['Graph','Trace a connection','Select a node in this example to see its role.'],
  assistant:['Assistant','Read with evidence','Ask about one paper or several. Follow a citation to the passage that supports the answer.',['Question','Retrieved passages','Answer with citations']],
  compare:['Compare','Read papers side by side','Choose papers to compare their methods, evidence and limitations.',['Methods','Results','Limitations']],
  review:['Review','Build a literature review','Turn selected sources into an outline with references to the papers behind it.',['Outline','Supporting sources','Markdown and BibTeX']]
};
const explanations={
  paper:'The paper connects authors, methods and findings.',
  author:'An author credited on this publication.',
  method:'An approach the authors used in the study.',
  dataset:'The data used to evaluate the method.',
  concept:'A topic that links this paper to related research.',
  evidence:'A quotation supporting the connection.',
  chunk:'The original passage containing the quotation.',
  domain:'The wider field of research.'
};
let graph;
async function sample(box){
  graph ??=fetch('./graph.svg').then(response=>{
    if(!response.ok) throw new Error();
    return response.text();
  });
  try {
    const svg=new DOMParser().parseFromString(await graph,'image/svg+xml').documentElement;
    if(svg.localName!=='svg') throw new Error();
    const note=document.createElement('p');
    note.setAttribute('aria-live','polite');
    box.append(svg,note);
    const nodes=svg.querySelectorAll('[data-node]');
    function choose(node){
      const name=node.textContent.trim().toLowerCase();
      note.textContent=explanations[name] || explanations[node.dataset.node];
      nodes.forEach(n=>n.setAttribute('aria-pressed',String(n===node)));
      svg.querySelectorAll('.kg-edge').forEach(line=>{
        const {from,to}=line.dataset;
        line.setAttribute('stroke-opacity', [from,to].includes(name)?1:.2);
      });
    }
    nodes.forEach(n=>{
      n.setAttribute('tabindex','0');
      n.setAttribute('role','button');
      n.onclick=()=>choose(n);
      n.onkeydown=e=>{if(['Enter',' '].includes(e.key)){e.preventDefault();choose(n);}};
    });
    choose(nodes[0]);
  } catch {
    graph=null;
    box.textContent='The example graph could not load. Try opening this tab again.';
  }
}
export function guide(dialog,key){
  const tabs=dialog.querySelector('.tabs');
  if(!tabs.childElementCount){
    for(const [id,[label]] of Object.entries(topics)){
      const tab=document.createElement('button');
      tab.dataset.panel=id;
      tab.textContent=label;
      tabs.append(tab);
    }
  }
  for(const tab of tabs.children) tab.setAttribute('aria-pressed',String(tab.dataset.panel===key));
  const [,title,description,items]=topics[key];
  dialog.querySelector('h3').textContent=title;
  dialog.querySelector('#description').textContent=description;
  const box=document.createElement('div');
  dialog.querySelector('#example').replaceChildren(box);
  if(key==='graph') sample(box);
  else items.forEach(label=>{
    const row=document.createElement('span');
    row.textContent=label;
    box.append(row);
  });
  if(!dialog.open) dialog.showModal();
}