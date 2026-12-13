# AWS deployment

Everything here is run by the owner, from a machine with credentials for account
439446323592. Nothing deploys automatically: there is no pipeline, no scheduled job and no
CDK call in CI except offline `cdk synth`. Every script that changes AWS shows what it will
do and asks for a typed confirmation, with no flag to skip it.

Region: ap-south-1 for everything except Bedrock (us-east-1, called cross-region by the
application). Development and production use the same stacks with `ENV_NAME=dev` or
`ENV_NAME=prod`.

## What gets created

| Stack                         | Contents                                                                                                                                                                                                                                                                                                           |
| ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `OnBusinessGem-Prod-Stateful` | KMS key (rotation on), versioned private S3 bucket, ECR repository (immutable tags, scan on push, keep 10), Cognito admin pool (no self sign-up, TOTP MFA required in prod, `admins` group, hosted sign-in domain, PKCE public client), two generated HMAC secrets, the 30 GiB encrypted gp3 SQLite data volume |
| `OnBusinessGem-Prod-App`      | VPC with two public subnets and no NAT, ALB (HTTPS, HTTP redirect, idle timeout 120 s), ACM certificate (DNS validated) unless one is supplied, Route 53 alias, one instance, c7g.xlarge in production and t4g.medium in development (IMDSv2, no key pair, no SSH, SSM only) with an Elastic IP, log groups, alarms and an encrypted alarm topic              |

Production keeps the stateful resources on stack deletion and has termination protection on
the stateful stack. Development removes them.

## Values only the owner can provide

| Value                         | Used for                                                    | Passed as                                                                |
| ----------------------------- | ----------------------------------------------------------- | ------------------------------------------------------------------------ |
| API domain (default `api.mobile.onbusiness.in`; `api-dev.mobile.onbusiness.in` for dev). The admin dashboard is served on the same host at `/admin/` | Certificate, ALB alias, Cognito callback, app links | `DOMAIN_NAME` |
| Route 53 public hosted zone `mobile.onbusiness.in` (ID `Z10186111GMKA8FBDSBOM`), delegated from GoDaddy, which holds `onbusiness.in`, by four NS records for `mobile` | DNS validation of the ACM certificate and the alias record | `HOSTED_ZONE_NAME`, `HOSTED_ZONE_ID` (both default to these values) |
| Existing ap-south-1 ACM certificate (optional)          | Skip creating one                    | `CERTIFICATE_ARN`                                                        |
| Alarm e-mail (optional)       | SNS subscription for alarms (confirm the e-mail)            | `ALARM_EMAIL`                                                            |
| Cognito hosted-domain prefix (optional, must be globally unique) | Admin sign-in URL        | `COGNITO_DOMAIN_PREFIX` (default `onbusiness-gem`, `onbusiness-gem-dev`) |
| CloudTrail (optional)         | Only if the account has no trail already                    | `CREATE_CLOUD_TRAIL=true`                                                |
| Admin e-mail address          | First dashboard user                                        | `create_admin_user.sh` argument                                          |
| FCM and APNs credentials, Apple team ID, Android signing SHA-256 | Push notifications and app links | see `docs/push-setup.md`                                       |

None of these are secrets except the push credentials, which go straight to Secrets Manager
and are never given to CDK or the instance role.

## Tools

- AWS CLI v2, signed in to account 439446323592 (`aws login` or SSO).
- Node 22 and pnpm 10 (`pnpm install --frozen-lockfile` at the repository root).
- Docker with buildx able to build `linux/arm64` (an ARM machine, or QEMU binfmt on x86).
- uv, for the Python owner scripts. With `aws login` credentials boto3 needs `botocore[crt]`,
  which the backend dev dependencies already include, so run them with `uv run` from
  `services/backend`.

## First deployment

Set the environment once per shell:

```bash
export ENV_NAME=prod   # api.mobile.onbusiness.in in the mobile.onbusiness.in hosted zone
export ALARM_EMAIL=prathamgarg108@gmail.com   # optional
```

1. Check Bedrock (already passed on 12 Dec 2026; repeat if the account changed):

   ```bash
   cd services/backend && uv run python ../../scripts/deploy/bedrock_smoke.py --extract-sample && cd -
   ```

2. Confirm the GoDaddy delegation: `dig +short NS mobile.onbusiness.in` must list the same four
   `awsdns` servers as `aws route53 get-hosted-zone --id Z10186111GMKA8FBDSBOM`. Without it the
   DNS-validated certificate never issues and the application stack waits, then fails.

   Synthesize offline and review the cdk-nag result (no AWS calls):

   ```bash
   scripts/deploy/synth.sh
   ```

3. Bootstrap CDK once per account and region:

   ```bash
   scripts/deploy/bootstrap.sh
   ```

4. Deploy. The script shows the diff, asks for `deploy prod`, then CDK asks again for any
   IAM or security-group broadening:

   ```bash
   scripts/deploy/deploy.sh
   ```

   Certificate DNS validation happens inside the hosted zone and usually takes a few
   minutes. The instance boots, mounts and formats the new data volume, and its service
   waits (retrying every 15 s) because no image exists yet.

5. Build and push the image, then start it:

   ```bash
   scripts/deploy/build_and_push_image.sh      # prints the immutable tag and stores it in SSM
   scripts/deploy/update_instance.sh           # restarts through SSM and waits for /v1/health/live
   ```

6. Create the first admin and sign in at `https://$DOMAIN_NAME/admin/`. Cognito e-mails a
   temporary password; the first sign-in sets a password and enrols a TOTP authenticator.

   ```bash
   scripts/deploy/create_admin_user.sh prathamgarg108@gmail.com
   ```

7. In the dashboard, start the first catalog refresh. Until it finishes, `/v1/health/ready`
   reports `catalog_index: false` and search returns no candidates.

8. Push notifications and app links: follow `docs/push-setup.md` (secrets, SNS platform
   applications, `ios-team-id` and `android-cert-sha256` SSM parameters), then run
   `scripts/deploy/update_instance.sh` so the new values are rendered into the environment.

9. Verify:

   ```bash
   cd services/backend && uv run python ../../scripts/deploy/smoke_test.py "https://$DOMAIN_NAME" && cd -
   scripts/deploy/gem_probe.sh          # GeM from the Elastic IP
   scripts/deploy/verify_backup.sh      # restore test against the S3 replica
   ```

   Record each result, with who ran it and when, in `docs/validation-report.md`.

10. Run live Gate A (five tenders), then Gate B (fifty tenders) using
    `docs/validation-templates.md` and `scripts/deploy/validation_report.sh`. Production
    readiness is declared only after Gate B passes.

## Releasing a new version

```bash
git checkout <commit> && scripts/deploy/build_and_push_image.sh && scripts/deploy/update_instance.sh
```

To roll back, put an earlier tag (`aws ecr describe-images`) into the image-tag parameter and
run `update_instance.sh` again:

```bash
aws ssm put-parameter --region ap-south-1 --overwrite --type String \
  --name /onbusiness/gem-tender-match/prod/image-tag --value <earlier-tag>
scripts/deploy/update_instance.sh
```

The image tag parameter is created by the application stack with the value `none`;
CloudFormation does not reset it on later deploys because its template value never changes.

Infrastructure changes: `scripts/deploy/diff.sh`, then `scripts/deploy/deploy.sh`.

## Instance type

Production runs c7g.xlarge (4 Graviton vCPUs, 8 GiB, not burstable) so catalog rebuilds, OCR
and embedding run at full speed. Development runs t4g.medium. The CPU credit alarms exist only
for burstable (T) types.

To change the type without a code change, set `INSTANCE_TYPE` (CDK context `instanceType`)
for diff and deploy. Any Graviton type is accepted:

```bash
INSTANCE_TYPE=t4g.xlarge ENV_NAME=prod scripts/deploy/diff.sh     # e.g. if c7g.xlarge has no capacity
INSTANCE_TYPE=t4g.xlarge ENV_NAME=prod scripts/deploy/deploy.sh
```

A type change alone stops and starts the instance in place (a few minutes of downtime). To
bump the type only for a full index rebuild (for example t4g.large or t4g.xlarge in
development), deploy with the variable, run the rebuild, then deploy again without it. Every
later deploy must set the same variable to keep the type, because the default comes from
`infra/cdk/lib/config.ts`.

## Instance replacement

Changes to user data (anything under `infra/cdk/instance/`) or a new Amazon Linux AMI replace
the instance. Replacement keeps the data volume, bucket, key and pool. `scripts/deploy/diff.sh`
shows it as the `App` instance being destroyed and a new one created.

The data volume is attached by the instance itself (`install.sh`), not by CloudFormation. The
new instance boots, takes over the Elastic IP and the load balancer target, and waits until
CloudFormation terminates the old instance at the end of the update. Termination shuts the old
instance down cleanly, which releases the volume; the new instance then attaches it, mounts it
by its filesystem UUID and starts the service. It restores from S3 only if `app.db` is
missing. Expect a few minutes of downtime. The volume lives in `ap-south-1b`; the instance must
stay in that zone.

Before a replacement:

- Wait until no catalog run is active. A run interrupted by the replacement can be resumed.
- Stacks deployed before the instance attached its own volume still have a CloudFormation
  `DataAttachment`, which the update deletes while the old instance is running. Stop the
  service and unmount the volume first so the detach is clean. The update then removes it:

  ```bash
  aws ssm send-command --region ap-south-1 --document-name AWS-RunShellScript \
    --instance-ids <old-instance-id> --parameters 'commands=["systemctl stop onbusiness-gem.service litestream.service","sync","umount /var/lib/onbusiness-gem"]'
  ```

  If the update fails and rolls back, the old instance keeps the volume: start the services
  again with `mount /var/lib/onbusiness-gem && systemctl start litestream.service onbusiness-gem.service`.

If the new instance cannot get the volume within 45 minutes, `install.sh` stops without
starting the service (see `/var/log/onbusiness-gem/install.log`). Once the volume is
available, run `/opt/onbusiness-gem/instance/install.sh` on the instance again.

## Deleting

Production: delete `OnBusinessGem-Prod-App` first. The stateful stack has termination
protection and its resources are retained; delete them by hand only if the data is no longer
needed. Development: `cdk destroy` both stacks; nothing is retained. No script automates
either.

## Security notes

- The instance role can read only the two application HMAC secrets, never the push
  credentials; can publish only to endpoints of the three named SNS platform applications;
  can invoke only the one Bedrock model ARN; and can write only the four S3 prefixes it
  uses. CDK tests in `infra/cdk/test` assert this.
- There is no SSH port and no key pair. Use SSM Session Manager or the scripts above.
- The ALB drops invalid header fields and redirects HTTP to HTTPS with the recommended TLS
  policy. Access logs are off (privacy and cost); the application logs metadata only.
