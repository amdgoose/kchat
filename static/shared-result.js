'use strict';
const sharedContent = document.getElementById('shared-content');
const sharedText = sharedContent.querySelector('pre').textContent;
const sharedMarkdown = markdownit({html: false, breaks: true, linkify: false});
sharedMarkdown.disable('image');
sharedMarkdown.validateLink = url => /^https?:\/\//i.test(url);
sharedMarkdown.renderer.rules.link_open = (tokens, index, options, env, renderer) => {
  tokens[index].attrSet('rel', 'noopener noreferrer');
  tokens[index].attrSet('target', '_blank');
  return renderer.renderToken(tokens, index, options);
};
sharedContent.innerHTML = sharedMarkdown.render(sharedText);
document.getElementById('share-copy').onclick = async event => {
  try {
    await navigator.clipboard.writeText(sharedText);
    event.target.textContent = 'Copié';
  } catch (_) { event.target.textContent = 'Sélectionne le texte pour le copier'; }
};
