#!/usr/bin/env python3
"""terraform アダプタの最小セルフチェック: python3 scripts/scan/test_terraform.py"""
import pathlib
import sys
import tempfile

TF = '''terraform {
  backend "s3" {
    bucket = "tfstate-prod"
    key    = "prod/network.tfstate"   # 行末コメントつき
    region = "ap-northeast-1"
  }
}

module "vpc"  { source = "../../modules/vpc" }
module "vpc2" { source = "../../modules/vpc" }

data "terraform_remote_state" "shared" {
  backend = "s3"
  config = { key = "prod/shared.tfstate" }
}

resource "aws_route53_record" "www" {
  zone_id = "Z123"
  name    = "www.example.com"
  type    = "A"
  records = ["203.0.113.10", "203.0.113.11"]
}

resource "aws_route53_record" "apex" {
  zone_id = "Z123"
  name    = "example.com"
  type    = "A"
  alias {
    name    = "d123.cloudfront.net"
    zone_id = "Z2FDTNDATAQYW2"
  }
}

resource "aws_s3_bucket" "logs" { bucket = "logs#not-a-comment" }
'''

d = tempfile.mkdtemp()
(pathlib.Path(d) / "envs").mkdir()
(pathlib.Path(d) / "envs" / "main.tf").write_text(TF, encoding="utf-8")

sys.argv = ["terraform.py", d]
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import terraform  # noqa: E402

edges, ref_count, states, records = terraform.scan()

# 1. state 一覧（行末コメントで key を取りこぼさない）
assert states == [{"dir": "envs", "backend": "s3", "key": "prod/network.tfstate",
                   "bucket": "tfstate-prod", "region": "ap-northeast-1",
                   "file": "envs/main.tf#L1"}], states

# 2. module の依存エッジ（同じ source を 2 回参照 → refs=2）
assert ref_count["../../modules/vpc"] == 2, ref_count
# 3. terraform_remote_state の参照エッジ（config 内の key を拾う）
assert ref_count["state:prod/shared.tfstate"] == 1, ref_count
assert edges[0]["uses"] == ["../../modules/vpc", "state:prod/shared.tfstate"], edges[0]
assert "module.vpc" in edges[0]["defines"] and "aws_s3_bucket.logs" in edges[0]["defines"], edges[0]

# 4. Route53 レコード（records と alias の両方）
assert [(r["method"], r["uri"], r["action"]) for r in records] == [
    ("A", "www.example.com", "203.0.113.10, 203.0.113.11"),
    ("A", "example.com", "alias → d123.cloudfront.net"),
], records

# クォート内の # をコメントとして切らない
assert terraform.attr('bucket = "logs#not-a-comment"', "bucket") == "logs#not-a-comment"
print("ok")
