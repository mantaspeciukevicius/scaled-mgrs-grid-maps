// Run only in Docker's build stage. Keep classic scripts separate and ordered.
import {transformSync} from 'esbuild';
import {readdirSync, readFileSync, writeFileSync} from 'node:fs';
import {gzipSync} from 'node:zlib';

for (const name of readdirSync('static')) {
    if (!/\.(js|css)$/.test(name)) continue;
    const file = 'static/' + name;
    const {code} = transformSync(readFileSync(file, 'utf8'), {
        loader: name.endsWith('.js') ? 'js' : 'css',
        minifyWhitespace: true,
        minifyIdentifiers: name.endsWith('.js'),
        // Preserve global names shared by scripts, and CSS values and colours.
        minifySyntax: false,
        charset: 'utf8',
    });
    writeFileSync(file, code);
    writeFileSync(file + '.gz', gzipSync(code, {level: 9}));
}
