/**
 * Exports the published ssquare studio template catalogue (and the demo media metadata) as a
 * JSON fixture for the Copilot. Run it from a *checkout of ssquare studio* (read-only use):
 *
 *   cd /path/to/ssquare-studio && npm ci --ignore-scripts
 *   npx tsx --tsconfig tsconfig.json /path/to/export-studio-catalogue.ts > catalogue.raw.json
 *   python integrations/ssquare-adapter/scripts/build_fixture.py catalogue.raw.json <studio-git-sha>
 *
 * It only calls the studio's own seed functions; it never writes to the studio repository.
 */
import { seedTemplates, seedCategories, seedAssets } from "@/lib/mock-data/seed";

const out = { categories: seedCategories(), templates: seedTemplates(), assets: seedAssets() };
process.stdout.write(JSON.stringify(out));
