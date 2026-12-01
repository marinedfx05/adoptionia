variable "region" {
  default = "eu-north-1"
}

variable "bucket_name" {
  default = "adoptionia-prod-md" # unique au monde
}

variable "my_ip" {
  description = "Votre adresse IP publique, seule autorisée en SSH"
}

variable "team_ips" {
  description = "IP publiques des autres membres de l'équipe, autorisées en SSH"
  type        = list(string)
  default     = []
}