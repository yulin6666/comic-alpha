/* The reader follows explicit edges, never page-number adjacency. */
export class BranchReader {
  constructor(book) {
    this.graph=book.interaction || null;
    this.enabled=!!this.graph;
    this.history=[];
    this.index=this.enabled?this.graph.pageIds.indexOf(this.graph.startPageId):0;
    if(this.index<0)this.index=0;
  }
  get node(){return this.enabled?this.graph.nodes[this.graph.pageIds[this.index]]:null;}
  choose(number) {
    const choice=this.node?.choices[number];
    const target=choice?this.graph.pageIds.indexOf(choice.targetPageId):-1;
    if(!choice||this.node.ending||target<0||target===this.index)throw new Error('This choice is unavailable. Go back and try again.');
    this.history.push(this.index);this.index=target;return this.index;
  }
  back(){if(this.history.length)this.index=this.history.pop();return this.index;}
  replay(number){
    const entry=this.node?.ending?this.node.replay?.[number]:null;
    if(entry?.action==='previous'){
      if(!this.history.length)throw new Error('There is no previous page in your reading history.');
      return this.back();
    }
    const target=entry?this.graph.pageIds.indexOf(entry.targetPageId):-1;
    if(target<0||target===this.index)throw new Error('This replay link is unavailable.');
    if(entry.targetPageId===this.graph.startPageId)return this.restart();
    const previous=this.history.lastIndexOf(target);
    this.history=previous>=0?this.history.slice(0,previous):[];
    this.index=target;return this.index;
  }
  restart(){this.history=[];this.index=this.enabled?this.graph.pageIds.indexOf(this.graph.startPageId):0;return this.index;}
}
