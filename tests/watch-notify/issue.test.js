// Rejoue le script EXTRAIT de watch-notify.yml (argv[2]) contre un faux client.
const fs = require('fs'), assert = require('assert');
const F = Object.getPrototypeOf(async function () {}).constructor;
const script = new F('github', 'context', fs.readFileSync(process.argv[2], 'utf8'));
const T = '[Veille] version-watch en echec';
async function joue(result, details, issues) {
  const faits = [];
  const note = nom => async a => { faits.push(a.state ? `${nom}:${a.state}` : nom); };
  Object.assign(process.env, { RESULT: result, DETAILS: details });
  await script({ rest: { issues: {
    listForRepo: async () => ({ data: issues }),
    create: note('create'), update: note('update'), createComment: note('comment'),
  } } }, { workflow: 'version-watch', serverUrl: 's', runId: 1, repo: { owner: 'o', repo: 'r' } });
  return faits.join(',');
}
const ouverte = d => [{ number: 7, title: T, body: `${d}\n\n[Execution](x)\n\ncc @o` }];
(async () => {
  const cas = [
    ['echec, aucune issue', 'failure', 'a', [], 'create'],
    ['echec, meme cause : silence', 'failure', 'a', ouverte('a'), ''],
    ['echec, cause changee', 'failure', 'b', ouverte('a'), 'update,comment'],
    ['echec sans cause connue, deja signale', 'failure', '', ouverte('Cause : voir le journal du run.'), ''],
    ['vert, issue ouverte', 'success', '', ouverte('a'), 'comment,update:closed'],
    ['vert, rien d ouvert', 'success', '', [], ''],
    ['annule : ni ouverture ni fermeture', 'cancelled', '', ouverte('a'), ''],
    ['issue d une autre veille', 'failure', 'a', [{ number: 1, title: 'autre', body: '' }], 'create'],
  ];
  for (const [nom, r, d, i, attendu] of cas) {
    assert.strictEqual(await joue(r, d, i), attendu, nom);
    console.log('ok  ', nom);
  }
})().catch(e => { console.error(e.message); process.exit(1); });
