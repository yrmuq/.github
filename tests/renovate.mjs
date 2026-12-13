import { readFileSync } from 'node:fs';
import assert from 'node:assert/strict';
const { applyPackageRules } = await import(process.argv[2] + '/dist/util/package-rules/index.js');
const {packageRules} = JSON.parse(readFileSync('default.json'));
for (const [currentVersion,updateType,isBreaking,expected] of [
  ['0.13.1','minor',false,false],['0.0.4','patch',false,false],
  ['0.13.1','patch',false,true],['1.1.1','minor',false,true],
  ['1.0.0','minor',true,false],['1.1.1','major',false,false],
  ['1.1.1','patch',undefined,false],['1.1.1','digest',undefined,true]
]) {
  const match = await applyPackageRules({packageRules, packageName:'x11rb',depName:'x11rb',
    manager:'cargo',currentVersion, updateType,isBreaking,packageFile:'Cargo.toml'});
  assert.equal(match.automerge, expected, currentVersion+' '+updateType);
  assert.equal(Boolean(match.groupName), expected);
}
