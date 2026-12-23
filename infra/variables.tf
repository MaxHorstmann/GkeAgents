variable "project_id" {
  type = string
}

variable "region" {
  type    = string
  default = "us-central1"
}

variable "zone" {
  type        = string
  default     = "us-central1-a"
  description = "Zonal cluster keeps cost down; switch to regional for HA."
}

variable "cluster_name" {
  type    = string
  default = "agents"
}

variable "sandbox_machine_type" {
  type    = string
  default = "n2-standard-4"
}

variable "sandbox_max_nodes" {
  type    = number
  default = 3
}
