# Illustrative sketch for the deployment story — see README "Deployment Sketch".
# Not intended to terraform apply as-is.
#
# Topology: images in ECR -> ECS Fargate services behind an ALB
# (/api/* -> backend, default -> frontend) -> RDS Postgres in private subnets.
# DATABASE_URL lives in SSM as a SecureString; container logs go to CloudWatch.

# --- Container registries ---
resource "aws_ecr_repository" "backend" {
  name = "uptime/backend"
}

resource "aws_ecr_repository" "frontend" {
  name = "uptime/frontend"
}

# --- Compute: ECS Fargate ---
resource "aws_ecs_cluster" "uptime" {
  name = "uptime"
}

resource "aws_ecs_task_definition" "backend" {
  family                   = "uptime-backend"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = 256
  memory                   = 512

  container_definitions = jsonencode([{
    name      = "backend"
    image     = "${aws_ecr_repository.backend.repository_url}:latest"
    portMappings = [{ containerPort = 8000 }]
    # Secret injected at runtime — never baked into the image or task def.
    secrets = [{
      name      = "DATABASE_URL"
      valueFrom = aws_ssm_parameter.database_url.arn
    }]
    logConfiguration = {
      logDriver = "awslogs"
      options   = { awslogs-group = aws_cloudwatch_log_group.uptime.name, awslogs-region = "eu-west-1", awslogs-stream-prefix = "backend" }
    }
  }])
  # A near-identical frontend task (nginx, port 80) is omitted for brevity.
}

resource "aws_ecs_service" "backend" {
  name            = "uptime-backend"
  cluster         = aws_ecs_cluster.uptime.id
  task_definition = aws_ecs_task_definition.backend.arn
  desired_count   = 1
  launch_type     = "FARGATE"

  network_configuration {
    subnets = ["subnet-private-a", "subnet-private-b"] # placeholder
  }
  # The load_balancer block wiring this service to the backend target group —
  # and the twin frontend service — are omitted for brevity.
}

# --- Load balancer: /api/* -> backend, everything else -> frontend ---
resource "aws_lb" "uptime" {
  name               = "uptime-alb"
  load_balancer_type = "application"
  subnets            = ["subnet-public-a", "subnet-public-b"] # placeholder
}

resource "aws_lb_listener_rule" "api" {
  listener_arn = "arn:aws:elasticloadbalancing:...:listener/placeholder"
  priority     = 10
  action {
    type             = "forward"
    target_group_arn = "arn:aws:elasticloadbalancing:...:targetgroup/backend" # :8000
  }
  condition {
    path_pattern { values = ["/api/*"] }
  }
  # Default listener action forwards to the frontend (nginx) target group.
}

# --- Database: RDS Postgres, private subnets only ---
resource "aws_db_instance" "uptime" {
  identifier          = "uptime-db"
  engine              = "postgres"
  engine_version      = "16"
  instance_class      = "db.t4g.micro"
  allocated_storage   = 20
  db_name             = "uptime"
  username            = "uptime"
  password            = "CHANGE-ME-managed-out-of-band"
  publicly_accessible = false
  db_subnet_group_name = "uptime-private" # private subnet pair, SG allows backend only
}

# --- Secrets & logs ---
resource "aws_ssm_parameter" "database_url" {
  name  = "/uptime/DATABASE_URL"
  type  = "SecureString"
  value = "postgresql+asyncpg://uptime:***@${aws_db_instance.uptime.address}:5432/uptime"
}

resource "aws_cloudwatch_log_group" "uptime" {
  name              = "/ecs/uptime"
  retention_in_days = 14
}
