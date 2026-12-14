# CC-: AWS serverless workflow + Linux EC2 learning project

This project implements an S3 upload pipeline with AWS Step Functions, three Lambda processing steps, DynamoDB metadata storage, and an HTTP lookup endpoint. A separate CloudFormation template provisions an Amazon Linux 2023 EC2 instance with SSH restricted to your public IP and Systems Manager enabled.

## Architecture

```text
file upload → private/versioned S3 bucket → starter Lambda → Step Functions
                                                    ├─ validate object (Lambda)
                                                    ├─ enrich metadata (Lambda)
                                                    └─ save item (Lambda) → DynamoDB
HTTP API GET /items?objectId=... → lookup Lambda → DynamoDB
```

The table uses `objectId = bucket#key` as its partition key and on-demand capacity. Objects are encrypted at rest, public access is blocked, and the table has point-in-time recovery. The maximum upload size defaults to 10 MiB and is configurable. Replace the enrichment step with your application's real business logic.

## Prerequisites

- AWS account and a configured AWS CLI profile (`aws configure` or AWS IAM Identity Center).
- AWS SAM CLI, Python 3.12, and Git.
- An AWS region where the selected services are available.

Check credentials with `aws sts get-caller-identity`. Deploy only in an account/region where you intend to own the resulting AWS resources. S3, DynamoDB point-in-time recovery, Step Functions, API Gateway, Lambda, and EC2 may incur charges. The EC2 instance continues to incur compute charges until stopped or terminated; delete the stack when finished.

## Deploy serverless application

From the repository root:

```powershell
sam validate --lint
sam build
sam deploy --guided
```

Use stack name `serverless-workflow`, choose the target region, accept the IAM role creation prompt, and save the configuration locally if desired. The deployment creates the upload bucket, DynamoDB table, HTTP API, Lambda functions, and Step Functions state machine.

Get deployed outputs:

```powershell
aws cloudformation describe-stacks --stack-name serverless-workflow --query "Stacks[0].Outputs" --output table
```

Upload a sample file (the bucket name is an output):

```powershell
aws s3 cp .\sample.txt s3://<UploadBucketName>/incoming/sample.txt
```

The S3 notification invokes the starter Lambda, which starts one state machine execution per object. View executions in AWS Step Functions Console, or use:

```powershell
aws stepfunctions list-executions --state-machine-arn <StateMachineArn> --max-results 10
```

Retrieve the `objectId` from the successful execution output (`<bucket>#incoming/sample.txt`) and call the HTTP API output:

```powershell
Invoke-RestMethod -Uri "<LookupApiUrl>?objectId=<bucket>%23incoming%2Fsample.txt"
```

## Launch, access, and manage Linux EC2

1. In the EC2 console, create or select a key pair and securely save the `.pem` private key. Do not commit it.
2. Pick a subnet in a VPC with a route to an Internet Gateway if SSH from the public internet is required. Restrict ingress to your current public IPv4 address as `x.x.x.x/32`.
3. Deploy the separate stack, substituting your real values:

```powershell
aws cloudformation deploy --template-file infra/ec2.yaml --stack-name linux-learning-ec2 --parameter-overrides VpcId=vpc-0123456789abcdef0 SubnetId=subnet-0123456789abcdef0 KeyPairName=my-key SshAllowedCidr=203.0.113.10/32 --capabilities CAPABILITY_IAM
```

4. Read the `PublicIp` and `InstanceId` outputs. On Linux/macOS, protect the key with `chmod 400 my-key.pem`; on Windows, ensure the key ACL permits only your Windows user. SSH with the default Amazon Linux account:

```bash
ssh -i my-key.pem ec2-user@<PublicIp>
```

5. Verify and manage the instance:

```bash
cat /etc/os-release
sudo dnf update -y
exit
aws ec2 describe-instances --instance-ids <InstanceId>
aws ec2 stop-instances --instance-ids <InstanceId>
aws ec2 start-instances --instance-ids <InstanceId>
```

You can also use Systems Manager Session Manager without opening SSH when the instance has SSM connectivity. Stop the instance between exercises; terminate/delete the stack to remove it and its security group/role. A stopped instance may still incur EBS storage charges.

## Git workflow

Clone or initialize a remote repository, then use the common lifecycle commands:

```bash
git clone <repository-url>
cd <repository>
git status
git checkout -b feature/workflow
git add .
git commit -m "Build AWS serverless workflow"
git fetch origin
git pull --rebase origin main
git push -u origin feature/workflow
git checkout main
git pull origin main
```

`git reset --soft HEAD~1` undoes the last commit while keeping changes staged; `git reset --hard HEAD~1` discards local changes and is destructive. To remove a local branch after merging use `git branch -d feature/workflow`; to delete a remote branch use `git push origin --delete feature/workflow`. `git fetch` downloads refs without merging; `git pull` fetches and integrates. Never commit AWS credentials, `.pem` files, or generated `.aws-sam` files.

## CI/CD with GitHub Actions (OIDC)

The workflow in `.github/workflows/deploy.yml` validates and builds on pushes to `main`, assumes an AWS role through GitHub OIDC (no long-lived AWS keys), then deploys the SAM stack. Configure repository variables:

- `AWS_REGION`: deployment region (for example `us-east-1`)
- `AWS_DEPLOY_ROLE_ARN`: ARN of a role dedicated to this repository's deployments

Create an IAM OIDC provider for `token.actions.githubusercontent.com` in the AWS account (if absent), with audience `sts.amazonaws.com`. Trust the deployment role only for your repository and branch, replacing `OWNER/REPO`:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Federated": "arn:aws:iam::<ACCOUNT_ID>:oidc-provider/token.actions.githubusercontent.com"},
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
        "token.actions.githubusercontent.com:sub": "repo:OWNER/REPO:ref:refs/heads/main"
      }
    }
  }]
}
```

Attach a least-privilege deployment policy for CloudFormation stack changes, Lambda/S3/API Gateway/Step Functions/DynamoDB resources, `iam:PassRole` limited to SAM-created execution roles, and access to the SAM artifact bucket. For initial setup, `sam deploy --guided` is simpler; then configure the GitHub role and push to `main` to demonstrate automated updates. Review the proposed permissions and constrain resource ARNs to this app's stack before production use.

## Cleanup

Empty the upload bucket, then delete the serverless stack; delete the EC2 stack separately:

```powershell
aws s3 rm s3://<UploadBucketName> --recursive
aws cloudformation delete-stack --stack-name serverless-workflow
aws cloudformation delete-stack --stack-name linux-learning-ec2
```

Confirm stack deletion in CloudFormation before considering the resources removed.
