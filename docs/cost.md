# Cost controls and historical estimates

The table below is an earlier planning snapshot. Its prices and monthly totals were not revalidated during this release review. The old ranking example covers three results. It cannot predict the current cost of comparing up to 50 summaries and returning up to five matches.

Browsing and catalog refresh reuse the local embedding model without a Bedrock call. Production starts with 10 document checks and can expand to 30 in groups of 10. A local test can exercise all 50 at once. The number of strong matches sought and the input sizes have changed, so the old limits on bids do not guarantee the previous bill. Changed documents, repairs, timeouts and later rankings can add requests. Reusing the same model does not guarantee the same bill. A smaller `MAX_CANDIDATES_PER_JOB` bounds cold reads without reducing browse results. The same cap is available under `tuning/max-candidates-per-job` after deploying the matching named SSM permission. Smaller `BATCH_SIZE` values can stop early if enough strong results appear, but may require extra ranking requests.

The server meters model responses, reserves room for parallel requests and uses a daily counter on the IST calendar. This is an application budget guard. Timed-out requests with unknown provider usage and costs outside this process require monitoring separately.

## Historical assumptions

All prices are USD on-demand list prices from the AWS Price List API (offers effective
1 December 2026, retrieved 13 December 2026). Region is ap-south-1 (Mumbai) except Bedrock,
which runs in us-east-1. A month is 730 hours. Free-tier credits that depend on account age
are ignored. Tax is excluded.

The often-quoted "about $16 a month" is only the EC2 instance. The load balancer and the
public IPv4 addresses each cost about as much again.

## Fixed infrastructure, one environment

| Item                       | Basis                                                                                | USD / month |
| -------------------------- | ------------------------------------------------------------------------------------ | ----------: |
| EC2 t4g.medium             | $0.0224 per hour (development; production runs c7g.xlarge, price not yet looked up) |       16.35 |
| T4g surplus CPU credits    | $0.04 per vCPU-hour; alarmed at any charge                                           |   0 planned |
| EBS gp3, 20 + 30 GiB       | $0.0912 per GB-month; baseline 3,000 IOPS and 125 MB/s included                      |        4.56 |
| Application Load Balancer  | $0.0239 per hour                                                                     |       17.45 |
| Load balancer capacity     | $0.008 per LCU-hour; 0.1 to 0.5 LCU on average at this traffic                       |  0.58–2.92 |
| Public IPv4 addresses      | $0.005 per address-hour; Elastic IP plus one per load balancer zone (3)              |       10.95 |
| S3 storage                 | $0.025 per GB-month; about 5 GB of text, index snapshots and backups                 |        0.13 |
| S3 requests                | $0.005 per 1,000 PUT; Litestream syncs at most every 10 s (8,640 a day) + compaction |       ≤ 1.50 |
| KMS                        | $1 per key + $0.03 per 10,000 requests; S3 Bucket Keys limit requests                |       ~1.05 |
| Secrets Manager            | $0.40 per secret: two HMAC secrets + FCM + APNs                                      |        1.60 |
| ECR                        | $0.10 per GB-month; at most 10 images, about 3 GB of unique layers                   |       ~0.30 |
| CloudWatch custom metrics  | $0.30 per metric; about 12 (3 application, 1 backup, host memory and disk)           |        3.60 |
| CloudWatch alarms          | $0.10 per standard alarm; 9 alarms                                                   |        0.90 |
| CloudWatch Logs            | $0.67 per GB ingested + $0.03 per GB-month stored; about 1 GB                        |       ~0.70 |
| Cognito user pool          | Essentials plan, $0.015 per MAU after 10,000 free MAU; one or two admins             |           0 |
| SNS mobile push            | First 1 million deliveries free, then $0.50 per million                              |           0 |
| Route 53                   | $0.50 per hosted zone if the zone is dedicated; alias queries to the ALB are free    |        0.50 |
| ACM certificate            | Public certificates are free                                                         |           0 |
| Data transfer out          | First 100 GB a month to the internet is free                                         |           0 |
| VPC                        | No NAT gateway and no interface endpoints                                            |           0 |
| **Fixed subtotal**         |                                                                                      | **≈ 60–63** |

Optional: a CloudTrail trail created by this stack (`createCloudTrail=true`) adds only S3
storage for management events, which is cents a month; the first copy of management events
is free.

## Bedrock (us-east-1), usage based

`openai.gpt-oss-120b-1:0` on-demand: $0.15 per million input tokens, $0.60 per million output
tokens. The example assumes cached reads within the reuse window.

| Unit                       | Tokens (input / output) |    USD |
| -------------------------- | ----------------------- | -----: |
| Typical tender extraction  | 6,000 / 600             | 0.0013 |
| Larger example extraction  | 25,000 / 2,048          | 0.0050 |
| One best-three ranking     | 12,000 / 1,500          | 0.0027 |
| Smoke test on 12 Dec 2026  | 731 / 307               | 0.0003 |

| Scenario                                          | USD / day | USD / month |
| ------------------------------------------------- | --------: | ----------: |
| Light: 300 new tender reads and 20 rankings a day |      0.43 |         ~13 |
| Busy: 2,000 new reads and 200 rankings a day      |      3.06 |         ~93 |
| Example at configured token limits          |      4.20 |        ~128 |

The ceiling comes from `BEDROCK_DAILY_INPUT_TOKEN_LIMIT` (20 million) and
`BEDROCK_DAILY_OUTPUT_TOKEN_LIMIT` (2 million); the worker stops calling Bedrock for the
rest of the IST day once either is reached.

## Totals

| Production month                     | USD  |
| ------------------------------------ | ---- |
| Light use                            | ~75  |
| Busy use                             | ~155 |
| Historical token-limit example  | ~190 |

A development environment deployed alongside costs another ≈ $60 a month in fixed charges,
almost all of it the load balancer, the public IPv4 addresses and the instance. Its stacks do
not retain data, so destroy it when it is not in use.

## Levers, if needed

- A one-year Compute Savings Plan lowers the EC2 line by roughly a third.
- Lower the Bedrock daily limits to cap spend more tightly.
- Shorter log retention or less verbose logging reduces CloudWatch Logs.
