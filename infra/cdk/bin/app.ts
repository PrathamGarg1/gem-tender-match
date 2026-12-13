#!/usr/bin/env node
import { App, Tags, Validations } from 'aws-cdk-lib';
import { AwsSolutionsChecks } from 'cdk-nag';
import { ApplicationStack } from '../lib/application-stack.js';
import { loadConfig } from '../lib/config.js';
import { StatefulStack } from '../lib/stateful-stack.js';

const app = new App();
const config = loadConfig(
  (key) =>
    (app.node.tryGetContext(key) as string | undefined) ??
    process.env[key.replace(/([A-Z])/g, '_$1').toUpperCase()],
);
const env = { account: config.account, region: config.region };
const title = config.envName === 'prod' ? 'Prod' : 'Dev';

const stateful = new StatefulStack(app, `OnBusinessGem-${title}-Stateful`, {
  env,
  config,
  description: `OnBusiness Tender Match ${config.envName} stateful resources`,
});
const application = new ApplicationStack(app, `OnBusinessGem-${title}-App`, {
  env,
  config,
  stateful,
  description: `OnBusiness Tender Match ${config.envName} application`,
});
application.addStackDependency(stateful);

Tags.of(app).add('Project', 'onbusiness-gem-tender-match');
Tags.of(app).add('Environment', config.envName);
Validations.of(app).addPlugins(new AwsSolutionsChecks(app, { verbose: true }));
