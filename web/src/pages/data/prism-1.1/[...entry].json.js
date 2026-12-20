import { modelFiles } from '../../../../scripts/open-models.mjs';
import { highlightAs } from '../../../../scripts/highlight.mjs';

export function getStaticPaths() {
  return modelFiles().map(({entry,data}) => ({params:{entry},props:{data}}));
}

export function GET({params,props}) {
  const body = params.entry.startsWith('runs/')
    ? props.data.map(({code,...detail}) => ({...detail,codeHtml:highlightAs(code,'bsl')}))
    : props.data;
  return Response.json(body);
}
